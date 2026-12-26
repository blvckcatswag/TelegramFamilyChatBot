import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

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
async def test_group_selection(monkeypatch, integration_db):
    db = await power.get_db()
    await db.execute("INSERT INTO ElectricityCard VALUES (-1,2,10)")
    monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": False}))
    schedule = AsyncMock(return_value=("🟢 Свет есть", None))
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
    monkeypatch.setattr(power, "schedule", schedule)
    cb = SimpleNamespace(data="sv:pl:1.1", message=AsyncMock(), from_user=SimpleNamespace(id=2),
                         answer=AsyncMock(), bot=AsyncMock())
    cb.message.chat.id = -1
    cb.message.message_id = 10
    await power.choose(cb)
    assert not await power.store.queues(-1)
    cb.data = "sg:add"
    await power.choose(cb)
    assert "sm:2:pl" in str(cb.message.answer.await_args.kwargs["reply_markup"])
    cb.message.message_id = 11
    cb.data = "sm:2:pl:1.1"
    cb.from_user.id = 3
    await power.choose(cb)
    assert not await power.store.queues(-1)
    cb.from_user.id = 2
    await power.choose(cb)
    assert cb.bot.edit_message_text.await_args.kwargs["message_id"] == 10
    assert "Полтава 1.1" in await power.morning_summary(-1, {})
    assert schedule.await_count == 1
    await power.save(-1, 2, "pl", "2.1")
    await asyncio.gather(power.render(-1, 2, {}), power.render(-1, 3, {}))
    assert schedule.await_count == 2
    assert "Полтава 2.1" in await power.morning_summary(-1, {})
    assert not await power.morning_summary(-2, {})


@pytest.mark.asyncio
async def test_limits_pages_and_lost_card(integration_db, monkeypatch):
    store = power.store
    await asyncio.gather(*(store.pin(-2, 7, "ky", f"{n}.1") for n in range(1, 6)))
    assert len(await store.queues(-2)) == 3
    chosen = {q["line"] for q in await store.queues(-2)}
    for n in range(1, 20):
        if f"{n}.1" in chosen:
            continue
        await store.pin(-2, n+10, "ky", f"{n}.1")
    await asyncio.gather(*(store.pin(-2, n+10, "ky", f"{n}.1") for n in (20, 21)))
    rows = await store.queues(-2)
    assert len(rows) == 20
    line = rows[0]["line"]
    assert await store.pin(-2, 40, "ky", line) == store.PINNED
    assert await store.pin(-2, 40, "ky", line) != store.PINNED
    assert await store.leave(-2, 40)
    assert len(await store.queues(-2)) == 20
    monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": False}))
    schedule = AsyncMock(return_value=("🟢 Свет есть", None))
    monkeypatch.setattr(power, "schedule", schedule)
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
    text, _ = await power.render(-2, 7, {})
    assert text.count("Киев ·") == 6
    text, _ = await power.render(-2, 7, {}, page=3)
    assert text.count("Киев ·") == 2
    assert (await power.morning_summary(-2, {})).count("Киев ") == 20
    schedule.reset_mock()
    bot = AsyncMock()
    await power.refresh_cards(bot)
    assert schedule.await_count == 20
    bot.edit_message_text.assert_not_awaited()
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_owner_confirmation_and_leave(integration_db, monkeypatch):
    from app.db.repositories import chats

    await chats.get_or_create_chat(-5, "Группа", 10)
    db = await power.get_db()
    await db.execute("""INSERT INTO "User"(chat_id,user_id,role) VALUES(-5,10,'owner')""")
    store = power.store
    await store.pin(-5, 11, "pl", "1.1")
    version = (await store.queues(-5))[0]["version"]
    assert await store.modify(-5, 11, version, "changes0") != store.UPDATED
    assert await store.modify(-5, 10, version, "unpin") != store.UNPINNED
    cb = SimpleNamespace(data=f"sm:10:confirm:{version}", message=AsyncMock(),
                         from_user=SimpleNamespace(id=10), answer=AsyncMock(), bot=AsyncMock())
    cb.message.chat.id = -5
    monkeypatch.setattr(power, "update_card", AsyncMock())
    await power.choose(cb)
    cb.message.reply_markup = cb.message.edit_text.await_args.kwargs["reply_markup"]
    cb.data = cb.message.reply_markup.inline_keyboard[0][0].callback_data
    await db.execute("""UPDATE "User" SET role='user'""")
    await power.choose(cb)
    assert await store.queues(-5)
    await db.execute("""UPDATE "User" SET role='owner'""")
    await store.pin(-5, 12, "pl", "1.1")
    await power.choose(cb)
    assert await store.queues(-5)
    await power.member_left(cb.bot, -5, 12)
    assert (await store.queues(-5, 11))[0]["user_id"] == 11
    version = (await store.queues(-5))[0]["version"]
    cb.data = f"sm:10:confirm:{version}"
    await power.choose(cb)
    cb.message.reply_markup = cb.message.edit_text.await_args.kwargs["reply_markup"]
    cb.data = cb.message.reply_markup.inline_keyboard[0][0].callback_data
    await power.choose(cb)
    assert not await store.queues(-5)
    assert not await db.fetchval("SELECT COUNT(*) FROM ElectricityWatch")
    await store.pin(-5, 11, "pl", "1.1")
    await power.choose(cb)
    assert await store.queues(-5)


@pytest.mark.asyncio
async def test_cold_lookup_and_warm_summary_share_schedule(monkeypatch):
    entering = asyncio.Event()
    release = asyncio.Event()

    async def summary():
        entering.set()
        await release.wait()
        return True

    monkeypatch.setattr(power, "live_source", summary)
    schedule = AsyncMock(return_value=("🟢 Свет есть", None))
    monkeypatch.setattr(power, "schedule", schedule)
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
    now = datetime.now(power.KYIV)
    cold = asyncio.create_task(power.lookup({}, "dtek-kem", "1.1", now))
    await entering.wait()
    warm = asyncio.create_task(power.lookup({"live": True}, "dtek-kem", "1.1", now))
    await asyncio.sleep(0)
    release.set()
    assert await cold == await warm
    assert await power.lookup({}, "dtek-kem", "1.1", now) == await cold
    schedule.assert_awaited_once()
