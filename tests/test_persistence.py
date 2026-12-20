"""Одни и те же сценарии на SQLite и PostgreSQL с настоящими транзакциями."""
import asyncio
import json
from contextlib import asynccontextmanager
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from app.db import database
from app.db.repositories import chats, home, reminders, roulette, users
from app.scheduler.runtime import create_scheduler, start_scheduler
from app.scheduler.timers import Timers
from app.services.games.roulette.engine import _parse_game
from app.services.games.roulette.service import RouletteService, timer_token
from app.utils.helpers import now_kyiv

pytestmark = pytest.mark.asyncio
CHAT = -1001234567890
OWNER = 5000000001
GUEST = 5000000002


@pytest_asyncio.fixture(autouse=True)
async def registered_chat(integration_db):
    await chats.get_or_create_chat(CHAT, "Тест", OWNER)
    await users.get_or_create_user(OWNER, CHAT, role="owner")
    await users.get_or_create_user(GUEST, CHAT)


async def test_concurrent_chores_respect_daily_limit_and_score_cap():
    await home.update_home_order(CHAT, 35)
    day = "2026-12-20"
    results = await asyncio.gather(*(
        home.complete_action(CHAT, user, "sweep", day, 10)
        for user in (OWNER, GUEST, OWNER, GUEST)
    ))
    assert sorted(r.gain for r in results) == [0, 0, 5, 10]
    assert await home.get_home_order(CHAT) == 100
    for user in (OWNER, GUEST):
        assert await home.get_home_actions_today(CHAT, user, day) == {"sweep"}
    await home.update_home_order(CHAT, -20)
    assert (await home.complete_action(CHAT, OWNER, "sweep", day, 10)).gain == 0
    assert (await home.complete_action(CHAT, OWNER, "sweep", "2026-12-21", 10)).gain == 10


async def test_only_one_concurrent_transfer_of_ownership():
    other = GUEST + 1
    await users.get_or_create_user(other, CHAT)
    results = await asyncio.gather(
        users.assign_owner(CHAT, GUEST, actor_id=OWNER),
        users.assign_owner(CHAT, other, actor_id=OWNER),
    )
    assert sorted(results) == [False, True]
    winner = GUEST if results[0] else other
    db = await database.get_db()
    assert await db.fetchval("SELECT owner_user_id FROM Chat WHERE chat_id=$1", CHAT) == winner
    owners = await db.fetch("""SELECT user_id FROM "User" WHERE chat_id=$1 AND role='owner'""", CHAT)
    assert owners == [{"user_id": winner}]


async def test_roulette_stale_message_and_concurrent_finish():
    await roulette.create_active_roulette(CHAT, 42, "[]")
    assert not await roulette.complete_round(CHAT, 41, "[]", GUEST)
    assert (await roulette.get_active_roulette(CHAT))["msg_id"] == 42
    participants = json.dumps([OWNER, GUEST])
    results = await asyncio.gather(*(
        roulette.complete_round(CHAT, 42, participants, user) for user in (OWNER, GUEST)
    ))
    assert sorted(results) == [False, True]
    assert await roulette.get_active_roulette(CHAT) is None
    db = await database.get_db()
    assert await db.fetch("SELECT loser_id FROM Roulette WHERE chat_id=$1", CHAT) == [
        {"loser_id": OWNER if results[0] else GUEST}
    ]


async def test_reminder_delete_scoped_to_chat_and_current_role():
    rid = await reminders.create_reminder(CHAT, OWNER, "Встреча", now_kyiv().isoformat())
    assert rid is not None
    assert not await reminders.delete_reminder(rid, CHAT - 1, OWNER)
    assert not await reminders.delete_reminder(rid, CHAT, GUEST)
    assert await users.assign_owner(CHAT, GUEST, actor_id=OWNER)
    assert await reminders.delete_reminder(rid, CHAT, GUEST)
    assert not await reminders.delete_reminder(rid, CHAT, OWNER)


@asynccontextmanager
async def restarted_scheduler(url, bot):
    await database.close_db()
    await database.init_db(url)
    scheduler = create_scheduler(url)
    timers = Timers(scheduler)
    try:
        await start_scheduler(bot, timers, "07:00", RouletteService(bot, timers))
        scheduler.pause()
        yield scheduler
    finally:
        if scheduler.running:
            scheduler.shutdown()
            await asyncio.sleep(0)  # AsyncIOScheduler завершает работу через call_soon.


async def test_two_restarts_reconcile_reminders(integration_db):
    bot = AsyncMock()
    future = now_kyiv() + timedelta(hours=1)
    past = now_kyiv() - timedelta(hours=1)
    overdue = await reminders.create_reminder(CHAT, OWNER, "Уже пора", past.isoformat())
    pending = await reminders.create_reminder(CHAT, GUEST, "Позже", future.isoformat())
    async with restarted_scheduler(integration_db, bot) as scheduler:
        job = scheduler.get_job(f"reminder_{pending}")
        assert job.next_run_time == future
        assert list(job.args) == [CHAT, pending, "Позже"]
        assert scheduler.get_job(f"reminder_{overdue}") is None
        assert [r["id"] for r in await reminders.get_active_reminders(CHAT)] == [pending]
        # Сбой между удалением из БД и отменой задания в планировщике.
        assert await reminders.delete_reminder(pending, CHAT, GUEST)
    async with restarted_scheduler(integration_db, bot) as scheduler:
        assert not any(job.id.startswith("reminder_") for job in scheduler.get_jobs())
    bot.send_message.assert_awaited_once()
    assert bot.send_message.await_args.args[0] == CHAT
    assert "Уже пора" in bot.send_message.await_args.args[1]


async def test_restart_keeps_persisted_turn_deadline(integration_db):
    bot = AsyncMock()
    players = json.dumps([{"id": OWNER, "name": "A"}, {"id": GUEST, "name": "B"}])
    await roulette.create_active_roulette(CHAT, 42, players)
    await roulette.update_active_roulette(CHAT, phase="playing", play_order=players, bullet_pos=4)
    game = _parse_game(await roulette.get_active_roulette(CHAT))
    token = timer_token(game)
    job_id = f"roulette_turn_{CHAT}"
    async with restarted_scheduler(integration_db, bot) as scheduler:
        Timers(scheduler).schedule_roulette_turn(CHAT, 30, token)
        deadline = scheduler.get_job(job_id).next_run_time
    async with restarted_scheduler(integration_db, bot) as scheduler:
        job = scheduler.get_job(job_id)
        assert list(job.args) == [CHAT, token]
        assert abs((job.next_run_time - deadline).total_seconds()) < 2
        assert (await roulette.get_active_roulette(CHAT))["current_idx"] == 0
