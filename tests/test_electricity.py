from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db.database import close_db, get_db, init_db
from app.services import electricity as power


def test_schedule():
    now = datetime.fromisoformat("2026-12-17T12:30:00+02:00")
    data = {
        "operator": {"updated_at": now.isoformat(), "stale": False},
        "group": {"state": "off", "next_at": "2026-12-17T14:00:00+02:00",
                  "next_state": "maybe", "today": [
                      {"kind": "off", "start": f"2026-12-17T{h}:00:00+02:00",
                       "end": f"2026-12-17T{h+1}:00:00+02:00"} for h in (12, 13)
                  ]},
    }
    result = power.describe(data, now)
    assert "12:00–14:00" in result
    assert "Возможно отключение" in result and "1 ч 30 мин" in result
    data["operator"]["stale"] = True
    assert "Нет свежих данных" in power.describe(data, now)


@pytest.mark.asyncio
async def test_selection(monkeypatch):
    await init_db("sqlite:///:memory:")
    try:
        await power.save(1, 2, "pl", "2.1")
        await power.save(1, 2, "pl", "4.2")
        await power.save(1, 3, "pl", "3.2")
        await power.save(2, 2, "pl", "1.2")
        db = await get_db()
        assert await db.fetchval("SELECT COUNT(*) FROM ElectricityLine") == 3
        message = MagicMock(answer=AsyncMock())
        message.chat.id = 1
        message.answer.return_value.message_id = 123
        monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
        monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": True}))
        await power.show(message, 2)
        text = message.answer.await_args.args[0]
        assert "Полтава · 4.2" in text and "Одесса" not in text
        assert "Нет подтверждённых данных" in text
        assert "уточните" not in text
        assert "soe.com.ua" not in str(message.answer.await_args.kwargs["reply_markup"])
        summary = await power.morning_summary(1, {})
        assert len(summary.splitlines()) == 2
        assert "Полтава 4.2 · ⚪ нет данных" in summary
        now = datetime.fromisoformat("2026-12-17T13:00:00+02:00")
        assert power.brief_status({
            "operator": {"updated_at": now.isoformat(), "stale": False},
            "group": {"state": "on", "next_state": "off", "next_at": now.replace(hour=15).isoformat()},
        }, now) == "🟢 Отключение в 15:00"
        bot = AsyncMock()
        message.bot = bot
        message.answer.return_value.message_id = 456
        await power.show(message, 2)
        assert message.answer.await_count == 2
        bot.edit_message_reply_markup.assert_awaited_once_with(
            chat_id=1, message_id=123, reply_markup=None)
        await power.update_card(bot, 1, 2, source_id=456)
        assert bot.edit_message_text.await_args.kwargs["message_id"] == 456
        await power.refresh_cards(bot)
        assert bot.edit_message_text.await_count == 2
        assert bot.edit_message_text.await_args.kwargs["message_id"] == 456
        bot.send_message.assert_not_called()

        from aiogram.exceptions import TelegramBadRequest
        bot.edit_message_text.side_effect = TelegramBadRequest(
            method=MagicMock(), message="message to edit not found")
        await power.refresh_cards(bot)
        assert await db.fetchval("SELECT COUNT(*) FROM ElectricityCard") == 0
        bot.send_message.assert_not_called()
    finally:
        await close_db()


@pytest.mark.asyncio
async def test_outage_alerts(monkeypatch):
    from app.services.electricity_alerts import set_muted, upcoming

    now = datetime.fromisoformat("2026-12-17T23:30:00+02:00")
    slot = {"kind": "off", "start": "2026-12-18T00:00:00+02:00",
            "end": "2026-12-18T02:00:00+02:00"}
    data = {"operator": {"updated_at": now.isoformat(), "stale": False},
            "group": {"state": "on", "tomorrow": [slot], "plan_status": "applies"}}
    assert upcoming(data, now)[2] == 30
    slot["kind"] = "maybe"
    assert upcoming(data, now) is None
    slot["kind"] = "off"
    data["operator"]["stale"] = True
    assert upcoming(data, now) is None
    data["operator"]["stale"] = False

    async def fetch(session, path):
        if path == "/summary":
            return {"demo": False}
        key = path.removeprefix("/groups/").replace("/", ":")
        return {**data, "group": {**data["group"], "key": key}}

    bot = AsyncMock()
    monkeypatch.setattr(power, "datetime", MagicMock(now=lambda tz: now,
                                                     fromisoformat=datetime.fromisoformat))
    monkeypatch.setattr(power, "fetch", fetch)
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
    await init_db("sqlite:///:memory:")
    try:
        db = await get_db()
        await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
        await db.execute("INSERT INTO ElectricityCard VALUES (-1,2,3)")
        await set_muted(-1, "ok", True)
        await db.execute("DELETE FROM ElectricityMigration")
        await power.store.migrate_legacy(db)
        await power.refresh_cards(bot)
        text = bot.send_message.await_args.args[1]
        assert "Одесса · 3.1" in text and "30 мин" in text
        assert "Ахтырка" not in text and "Полтава" not in text
        slot["end"] = "2026-12-18T03:00:00+02:00"
        await power.refresh_cards(bot)
        assert bot.send_message.await_count == 2
        assert "ОБНОВЛЕНИЕ ГРАФИКА" in bot.send_message.await_args.args[1]
        await db.execute("UPDATE ElectricityQueue SET warning=1 WHERE city='ok'")
        await power.refresh_cards(bot)
        assert bot.send_message.await_count == 3
        assert "Ахтырка" in bot.send_message.await_args.args[1]
        assert "Одесса" not in bot.send_message.await_args.args[1]
    finally:
        await close_db()
