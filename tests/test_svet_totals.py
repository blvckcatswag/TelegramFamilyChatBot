from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.db.database import init_db, close_db
from app.services import electricity as power


def test_overlapping_and_missing():
    now = datetime(2026, 12, 18, tzinfo=power.KYIV)
    def slot(kind, a, b):
        return dict(kind=kind, start=(now + timedelta(minutes=a)).isoformat(),
                    end=(now + timedelta(minutes=b)).isoformat())
    g = dict(plan_status="applies", state="on",
             today=[slot("maybe", 0, 120), slot("off", -60, 30),
                    slot("off", 0, 60), slot("off", 1410, 1510)])
    assert power.daily_totals(g, now) == (1290, 90, 60)
    text = power.describe(dict(group=g, operator=dict(stale=False, updated_at=now.isoformat())), now)
    assert "21 ч 30 мин" in text and "1 ч 30 мин" in text
    for change in [dict(today=[]), dict(state="unknown"), dict(plan_status="unknown"),
                   dict(today=[slot("unknown", 1, 10)]), dict(today=[slot("off", -80, -30)])]:
        assert power.daily_totals({**g, **change}, now) is None


@pytest.mark.parametrize("month,day,length", [(3, 29, 23), (10, 25, 25)])
def test_dst(month, day, length):
    now = datetime(2026, month, day, tzinfo=power.KYIV)
    end = now + timedelta(days=1)
    group = dict(plan_status="applies", state="off",
                 today=[dict(kind="off", start=now.isoformat(), end=end.isoformat())])
    assert power.daily_totals(group, now) == (0, length * 60, 0)


@pytest.mark.asyncio
async def test_group_selection(monkeypatch):
    await init_db("sqlite:///:memory:")
    try:
        db = await power.get_db()
        await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
        monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": False}))
        schedule = AsyncMock(return_value=("🟢 Свет есть", None))
        monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
        monkeypatch.setattr(power, "schedule", schedule)
        text, kb = await power.render(-1, 2, {})
        assert "Полтава · нажмите" in text and schedule.await_count == 2
        assert "sv:pl" in str(kb)
        assert "Полтава · выберите" in await power.morning_summary(-1, {})
        update = AsyncMock()
        monkeypatch.setattr(power, "update_card", update)
        cb = SimpleNamespace(data="sv:pl", message=AsyncMock(), from_user=SimpleNamespace(id=2),
                             answer=AsyncMock(), bot=AsyncMock())
        cb.message.chat.id = -1
        cb.message.message_id = 10
        await power.choose(cb)
        keyboard = str(cb.message.edit_reply_markup.await_args.kwargs["reply_markup"])
        for line in power.LINES:
            assert f"sv:pl:{line}" in keyboard
            cb.data = f"sv:pl:{line}"
            await power.choose(cb)
            assert f"Полтава {line}" in await power.render(-1, 3, {}, compact=True)
        await power.save(-1, 3, "pl", "3.2")
        assert "Полтава 6.2" in await power.render(-1, 2, {}, compact=True)
        assert "Полтава 3.2" in await power.morning_summary(-1, {})
        assert await power.morning_summary(-2, {}) == ""
        assert await power.morning_summary(99, {}) == ""
        cb.data = "sv:pl:9.9"
        await power.choose(cb)
        cb.answer.assert_awaited_with("Неизвестная линия")
    finally:
        await close_db()
