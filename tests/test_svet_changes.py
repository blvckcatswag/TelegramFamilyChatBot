from datetime import datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from app.db.database import init_db, close_db
from app.services import electricity as power
from app.services.electricity_alerts import changes, notify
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
    assert power.brief_status(power.describe(data, NOW)) == "🔴 Включение в 14:00"
    assert parse_sumy(PAGE, "3.1", NOW) is None
    assert parse_sumy(PAGE, "5.1", NOW + timedelta(hours=1)) is None
    assert parse_sumy(PAGE, "5.1", NOW + timedelta(days=1)) is None
    assert parse_sumy(PAGE.replace("16:00", "???"), "5.1", NOW) is None


@pytest.mark.asyncio
async def test_fallback_when_primary_down(monkeypatch):
    await init_db("sqlite:///:memory:")
    try:
        await power.save(-1, 2, "ok", "5.1")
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
        await power.save(-1, 2, "pl", "1.1")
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
        db = await power.get_db()
        await db.execute("UPDATE ElectricityQueue SET changes=0,warning=0")
        slot["end"] = NOW.replace(hour=12).isoformat()
        await notify(bot, -1, candidates, now)
        assert bot.send_message.await_count == 3
    finally:
        await close_db()


@pytest.mark.asyncio
async def test_warning_only_group_does_not_consume_personal_changes(integration_db):
    db = await power.get_db()
    await power.store.started(7)
    for chat in (-1, -2):
        await power.save(chat, 7, "pl", "1.1")
        version = (await power.store.queues(chat))[0]["version"]
        await power.store.modify(chat, 7, version, "mywarning1" if chat == -1 else "mychanges1")
    await db.execute("UPDATE ElectricityQueue SET changes=0,warning=0")
    await db.execute("INSERT INTO ElectricityMute VALUES (7,'pl')")
    bot = AsyncMock()
    slot = {"kind": "off", "start": NOW.replace(hour=14).isoformat(), "end": NOW.replace(hour=15).isoformat()}
    data = {"operator": {"updated_at": NOW.isoformat(), "stale": False},
            "group": {"plan_status": "applies", "state": "on", "today": [slot]}}
    candidates = [("pl", "Полтава", "1.1", data)]
    await notify(bot, -2, candidates, NOW)
    slot["end"] = NOW.replace(hour=16).isoformat()
    for chat in (-1, 7, -2, -2):
        await notify(bot, chat, candidates, NOW)
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == 7
    assert "16:15" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
async def test_personal_consent_and_delivery_after_restart(integration_db):
    store = power.store
    for user in (11, 12):
        await store.pin(-1, user, "pl", "1.1")
    version = (await store.queues(-1))[0]["version"]
    assert "/start" in await store.modify(-1, 11, version, "mywarning2")
    assert (await store.queues(-1, 11))[0]["personal_warning"] == 0
    await store.started(11)
    await store.started(12)
    assert await store.modify(-1, 11, version, "mywarning2") == store.PERSONAL
    assert await store.modify(-1, 12, version, "mywarning1") == store.PERSONAL
    slot = {"kind": "off", "start": (NOW + timedelta(minutes=20)).isoformat(),
            "end": (NOW + timedelta(hours=1)).isoformat()}
    data = {"operator": {"updated_at": NOW.isoformat(), "stale": False},
            "group": {"plan_status": "applies", "state": "on", "today": [slot]}}
    candidates = [("pl", "Полтава", "1.1", data)]
    bot = AsyncMock()
    bot.send_message.side_effect = [RuntimeError("blocked"), None, None]
    await notify(bot, -1, candidates, NOW)
    assert [call.args[0] for call in bot.send_message.await_args_list] == [12, -1]
    await close_db()
    await init_db(integration_db)
    db = await power.get_db()
    await db.execute("UPDATE ElectricityQueue SET warning=0")
    await notify(bot, -1, candidates, NOW)
    await notify(bot, -1, candidates, NOW)
    assert [call.args[0] for call in bot.send_message.await_args_list] == [12, -1, 11]


@pytest.mark.asyncio
@pytest.mark.parametrize("another", [False, True])
async def test_conditional_baseline_when_owner_mutes(integration_db, another):
    from app.db.repositories import chats

    store = power.store
    db = await power.get_db()
    await chats.get_or_create_chat(-1)
    await db.execute("""INSERT INTO "User"(chat_id,user_id,role) VALUES(-1,10,'owner')""")
    await store.started(11)
    await store.pin(-1, 11, "pl", "1.1")
    version = (await store.queues(-1))[0]["version"]
    slot = {"kind": "off", "start": NOW.replace(hour=14).isoformat(), "end": NOW.replace(hour=15).isoformat()}
    data = {"operator": {"updated_at": NOW.isoformat(), "stale": False},
            "group": {"plan_status": "applies", "state": "on", "today": [slot]}}
    candidates = [("pl", "Полтава", "1.1", data)]
    bot = AsyncMock()
    await notify(bot, -1, candidates, NOW)
    await store.modify(-1, 11, version, "mychanges2")
    if another:
        await store.pin(-2, 11, "pl", "1.1")
        await store.modify(-2, 11, (await store.queues(-2))[0]["version"], "mychanges1")
        await notify(bot, -2, candidates, NOW)
    slot["end"] = NOW.replace(hour=16).isoformat()
    await notify(bot, -1, candidates, NOW)
    await store.modify(-1, 10, version, "changes0")
    await notify(bot, -1, candidates, NOW)
    assert [call.args[0] for call in bot.send_message.await_args_list] == ([-1, 11] if another else [-1])
    slot["end"] = NOW.replace(hour=17).isoformat()
    await notify(bot, -1, candidates, NOW)
    assert bot.send_message.await_args.args[0] == 11
    assert "16:15 → 14:15–17:15" in bot.send_message.await_args.args[1]


@pytest.mark.asyncio
@pytest.mark.parametrize("transition", ["personal", "merge_old", "merge_new"])
@pytest.mark.parametrize("another", [False, True])
@pytest.mark.parametrize("last_hour", [15, 16])
async def test_reactivate_personal_changes(integration_db, transition, another, last_hour):
    from app.db.repositories import chats

    store = power.store
    db = await power.get_db()
    await store.started(11)
    await chats.get_or_create_chat(-1)
    await store.pin(-1, 11, "pl", "1.1")
    version = (await store.queues(-1))[0]["version"]
    await store.modify(-1, 11, version, "mychanges1")
    slot = {"kind": "off", "start": NOW.replace(hour=14).isoformat(), "end": NOW.replace(hour=15).isoformat()}
    data = {"operator": {"updated_at": NOW.isoformat(), "stale": False},
            "group": {"plan_status": "applies", "state": "on", "today": [slot]}}
    candidates = [("pl", "Полтава", "1.1", data)]
    bot = AsyncMock()
    await notify(bot, -1, candidates, NOW)
    await store.modify(-1, 11, version, "mychanges2")
    if another:
        await store.pin(-2, 11, "pl", "1.1")
        await store.modify(-2, 11, (await store.queues(-2))[0]["version"], "mychanges1")
    slot["end"] = NOW.replace(hour=16).isoformat()
    await notify(bot, -1, candidates, NOW)
    assert [call.args[0] for call in bot.send_message.await_args_list] == [-1]
    chat = -1
    if transition == "personal":
        await store.modify(-1, 11, version, "mychanges0")
        await store.modify(-1, 11, version, "mychanges1")
    else:
        await chats.get_or_create_chat(-3)
        await store.pin(-3, 12, "pl", "1.1")
        await db.execute("UPDATE ElectricityQueue SET changes=0 WHERE chat_id=-3")
        old, chat = (-1, -3) if transition == "merge_old" else (-3, -1)
        await chats.migrate_chat(old, chat)
    slot["end"] = NOW.replace(hour=last_hour).isoformat()
    await notify(bot, chat, candidates, NOW)
    private = [c.args[1] for c in bot.send_message.await_args_list if c.args[0] == 11]
    previous = 15 if another else 16
    if previous == last_hour:
        assert not private
    else:
        assert len(private) == 1 and f"{previous}:15 → 14:15–{last_hour}:15" in private[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("newer", [-1, -2])
async def test_switch_between_groups_with_different_plan_revisions(integration_db, newer):
    store = power.store
    await store.started(11)
    bot = AsyncMock()
    slot = {"kind": "off", "start": NOW.replace(hour=14).isoformat(), "end": NOW.replace(hour=15).isoformat()}
    data = {"operator": {"updated_at": NOW.isoformat(), "stale": False},
            "group": {"plan_status": "applies", "state": "on", "today": [slot]}}
    candidates = [("pl", "Полтава", "1.1", data)]
    versions = {}
    for chat in (-1, -2):
        await store.pin(chat, 11, "pl", "1.1")
        versions[chat] = (await store.queues(chat))[0]["version"]
        await notify(bot, chat, candidates, NOW)
    await store.modify(-1, 11, versions[-1], "mychanges1")
    slot["end"] = NOW.replace(hour=16).isoformat()
    await notify(bot, newer, candidates, NOW)
    await store.modify(-1, 11, versions[-1], "mychanges0")
    await close_db()
    await init_db(integration_db)
    await store.modify(-2, 11, versions[-2], "mychanges1")
    await notify(bot, -2, candidates, NOW)
    slot["end"] = NOW.replace(hour=17).isoformat()
    await notify(bot, -2, candidates, NOW)
    private = [c.args[1] for c in bot.send_message.await_args_list if c.args[0] == 11]
    assert len(private) == (2 if newer == -1 else 1)
    assert "16:15 → 14:15–17:15" in private[-1]


@pytest.mark.asyncio
async def test_existing_plans_upgrade(integration_db):
    db = await power.get_db()
    await db.execute("DROP TABLE ElectricityPlan")
    await db.execute("""CREATE TABLE ElectricityPlan (
        chat_id BIGINT NOT NULL, city TEXT NOT NULL, line TEXT NOT NULL, day TEXT NOT NULL,
        periods TEXT NOT NULL, token TEXT, PRIMARY KEY(chat_id,city,line,day))""")
    await db.execute("INSERT INTO ElectricityPlan VALUES (-1,'pl','1.1','2026-12-20','14:15–15:15',NULL)")
    await close_db()
    await init_db(integration_db)
    row = await (await power.get_db()).fetchrow("SELECT * FROM ElectricityPlan")
    assert row["periods"] == "14:15–15:15" and row["revision_ns"] == 0
