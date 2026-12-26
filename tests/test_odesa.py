from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.services import electricity as power
from app.services.electricity_alerts import changes, notify
from app.services.kolybude import parse_queue

NOW = datetime(2026, 12, 21, 0, 5, tzinfo=power.KYIV)
PAGE = """<script>{"region":"odesa","operator":null,"queue":"3.1"}</script>
<h2><time datetime="2026-12-21">Сегодня, 21 декабря</time></h2>
<p>Плановые отключения 13:00–17:00. Всего без света по графику 4 ч.</p>
<p>Проверено 20.12 23:43 · График обновлён 20.12 22:40</p>"""


def parse(page):
    return parse_queue(page, "dtek-oem", "3.1", NOW)


def test_midnight_and_end_of_day():
    data = parse(PAGE.replace("17:00", "24:00"))
    assert data["operator"]["updated_at"] == "2026-12-20T23:43:00+02:00"
    assert data["group"]["today"][0]["end"] == "2026-12-22T00:00:00+02:00"
    assert parse_queue(PAGE, "dtek-oem", "3.1", NOW + timedelta(minutes=30)) is None


@pytest.mark.parametrize("old,new", [
    ("odesa", "sumy"), ("3.1", "3.2"), ("2026-12-21", "2026-12-20"),
    ("20.12", "19.12"), ("20.12 23:43", "21.12 00:06"),
    ("17:00", "25:00"), ("17:00", "12:00"), ("17:00", "17:00, ???"),
])
def test_wrong_or_incomplete_page(old, new):
    assert parse(PAGE.replace(old, new)) is None


@pytest.mark.asyncio
async def test_primary_and_emergency_take_precedence(monkeypatch):
    backup = AsyncMock()
    monkeypatch.setattr(power, "queue_schedule", backup)
    data = parse(PAGE)
    for emergency in (False, True):
        if emergency:
            data["group"].update({"class": "emergency", "today": []})
        primary = power.describe(data, NOW), data
        assert await power.with_backup(None, "dtek-oem", "3.1", NOW, primary) == primary
    backup.assert_not_awaited()


@pytest.mark.asyncio
async def test_empty_primary_uses_backup_once_and_preserves_tomorrow(monkeypatch, integration_db):
    old = parse(PAGE)
    await changes(1, "od", "3.1", old, NOW, seed=True)
    primary = parse(PAGE)
    tomorrow = [{"kind": "off", "start": "2026-12-22T12:00:00+02:00",
                 "end": "2026-12-22T13:00:00+02:00"}]
    primary["group"].update(today=[], tomorrow=tomorrow)
    extra = parse(PAGE.replace("17:00.", "17:00, 20:00–21:30.").replace("4 ч.", "5 ч 30 мин."))
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=extra))
    text, data = await power.with_backup(None, "dtek-oem", "3.1", NOW, ("🟢 Свет есть", primary))
    assert "Коли буде" in text and "20:00–21:30" in text
    assert data["group"]["tomorrow"] == tomorrow
    bot = AsyncMock()
    for _ in range(2):
        await notify(bot, 1, [("od", "Одесса", "3.1", data)], NOW)
    bot.send_message.assert_awaited_once()
    assert "20:00–21:30" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_missing_data_is_not_cancellation(monkeypatch, integration_db):
    old = parse(PAGE)
    await changes(1, "od", "3.1", old, NOW, seed=True)
    empty = parse(PAGE)
    empty["group"]["today"] = []
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(side_effect=TimeoutError))
    _, data = await power.with_backup(None, "dtek-oem", "3.1", NOW, ("🟢 Свет есть", empty))
    assert await changes(1, "od", "3.1", data, NOW) == []
    clear = parse(PAGE.replace("Плановые отключения 13:00–17:00. Всего без света по графику 4 ч.",
                               "Отключений не предусмотрено."))
    assert "отменено" in (await changes(1, "od", "3.1", clear, NOW))[0]


@pytest.mark.asyncio
async def test_render_caches_backup_and_reports_source(monkeypatch, integration_db):
    from app.services.power_report import summarize

    monkeypatch.setattr(power, "fetch", AsyncMock(side_effect=TimeoutError))
    monkeypatch.setattr(power, "datetime", type("Clock", (), {
        "now": staticmethod(lambda tz: NOW), "fromisoformat": datetime.fromisoformat,
    }))
    async def fallback(session, operator, line, now):
        if operator == "dtek-oem":
            return parse_queue(PAGE, operator, line, now)
    backup = AsyncMock(side_effect=fallback)
    monkeypatch.setattr(power, "queue_schedule", backup)
    cache = {}
    db = await power.get_db()
    await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
    await db.execute("DELETE FROM ElectricityMigration")
    await power.store.migrate_legacy(db)
    await power.save(-2, 5, "od", "3.1")
    for chat in (-1, -2):
        text, markup = await power.render(chat, 5, cache)
        assert "Одесса · 3.1" in text and "Отключение в 13:00" in text
        await db.execute("INSERT INTO ElectricityCard VALUES ($1,5,42)", chat)
        msg = SimpleNamespace(chat=SimpleNamespace(id=chat), message_id=42, answer=AsyncMock())
        cb = SimpleNamespace(message=msg, from_user=SimpleNamespace(id=5), answer=AsyncMock(),
                             data=markup.inline_keyboard[0][0].callback_data)
        await power.choose(cb)
        assert "13:00–17:00" in msg.answer.await_args.args[0]
    assert backup.await_count == 2  # Одесса и Ахтырка по одному разу на весь опрос
    report = summarize(cache, power.CITIES, 0, NOW)
    assert "Одесса · актуально · резерв Коли буде" in report.cities[0]
