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
        monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": True}))
        await power.show(message, 2)
        text = message.answer.await_args.args[0]
        assert "Полтава · 4.2" in text and "Одесса · 3.1" in text
        assert "Нет подтверждённых данных" in text
    finally:
        await close_db()
