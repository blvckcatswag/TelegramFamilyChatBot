from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.db.database import init_db, close_db
from app.services import electricity as power
from app.services.electricity_alerts import changes, notify, set_muted
from app.services.kolybude import parse_queue


def parse_sumy(page, line, now):
    return parse_queue(page, "sumyoblenergo", line, now)


NOW = datetime(2026, 12, 20, 11, 15, tzinfo=power.KYIV)
PAGE = """<script>{"region":"sumy","queue":"5.1"}</script>
<h2><time datetime="2026-12-20">Сегодня, 20 декабря 2026</time></h2>
<p class="text">Плановые отключения 10:00–14:00, 16:00–20:00. Всего без света по графику 8 ч.</p>
<p>Проверено 11:08 · График обновлён 00:05</p>"""


def test_sumy():
    data = parse_sumy(PAGE, "5.1", NOW)
    assert power.daily_totals(data["group"], NOW) == (960, 480, 0)
    assert power.brief_status(power.describe(data, NOW)) == "🔴 → 🟢 в 14:00"
    assert parse_sumy(PAGE, "3.1", NOW) is None
    assert parse_sumy(PAGE, "5.1", NOW + timedelta(hours=1)) is None
    assert parse_sumy(PAGE, "5.1", NOW + timedelta(days=1)) is None
    assert parse_sumy(PAGE.replace("16:00", "???"), "5.1", NOW) is None


@pytest.mark.asyncio
async def test_fallback_when_primary_down(monkeypatch):
    await init_db("sqlite:///:memory:")
    try:
        db = await power.get_db()
        await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
        monkeypatch.setattr(power, "fetch", AsyncMock(side_effect=TimeoutError))
        async def backup(session, operator, line, now):
            if operator == "sumyoblenergo":
                return {"operator": {"updated_at": now.isoformat(), "stale": False},
                        "group": {"state": "off", "today": []}}
        monkeypatch.setattr(power, "queue_schedule", backup)
        assert "Ахтырка 5.1 · 🔴" in await power.morning_summary(-1, {})
    finally:
        await close_db()


@pytest.mark.asyncio
async def test_reschedule():
    await init_db("sqlite:///:memory:")
    try:
        bot = AsyncMock()
        for hour in (8, 9, 10):
            start = NOW.replace(hour=hour, minute=0)
            now = start - timedelta(minutes=30)
            slot = dict(kind="off", start=start.isoformat(), end=NOW.replace(minute=0).isoformat())
            data = dict(operator=dict(updated_at=now.isoformat(), stale=False),
                        group=dict(plan_status="applies", state="on", today=[slot]))
            candidates = [("pl", "Полтава", "1.1", data)]
            await changes(-1, "pl", "1.1", data, now, seed=True)
            await notify(bot, -1, candidates, now)
            await notify(bot, -1, candidates, now)
            assert bot.send_message.await_count == hour - 7
            msg = bot.send_message.await_args.args[1]
            if hour == 8:
                assert "Плановое отключение" in msg
            else:
                assert "ОБНОВЛЕНИЕ ГРАФИКА" in msg
                assert f"{hour-1:02}:00–11:00 → {hour:02}:00–11:00" in msg
                assert "30 мин" in msg
        await set_muted(-1, "pl", True)
        slot["end"] = NOW.replace(hour=12).isoformat()
        await notify(bot, -1, candidates, now)
        assert bot.send_message.await_count == 3
    finally:
        await close_db()
