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
        monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": True}))
        await power.show(message, 2)
        text = message.answer.await_args.args[0]
        assert "Полтава · 4.2" in text and "Одесса · 3.1" in text
        assert "Нет подтверждённых данных" in text
        assert "уточните" not in text
        assert "soe.com.ua" in str(message.answer.await_args.kwargs["reply_markup"])
        summary = await power.morning_summary(1, {})
        assert len(summary.splitlines()) == 4
        assert "Полтава 4.2 · ⚪ нет данных" in summary
        assert power.brief_status("🟢 Свет есть\n15:00 · 🔴 Света нет (через 2 ч)") == "🟢 → 🔴 в 15:00"
        bot = AsyncMock()
        message.bot = bot
        await power.show(message, 2)
        message.answer.assert_awaited_once()
        assert bot.edit_message_text.await_args.kwargs["message_id"] == 123
        monkeypatch.setattr("app.scheduler.jobs.get_bot", lambda: bot)
        await power.refresh_cards()
        assert bot.edit_message_text.await_count == 2
        bot.send_message.assert_not_called()

        from aiogram.exceptions import TelegramBadRequest
        bot.edit_message_text.side_effect = TelegramBadRequest(
            method=MagicMock(), message="message to edit not found")
        await power.refresh_cards()
        assert await db.fetchval("SELECT COUNT(*) FROM ElectricityCard") == 0
        bot.send_message.assert_not_called()
    finally:
        await close_db()
