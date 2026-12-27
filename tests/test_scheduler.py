import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.db.repositories import reminders, roulette
from app.scheduler import jobs
from app.scheduler.execution import BotExecutor, JobContext, current_job
from app.scheduler.runtime import create_scheduler, start_scheduler
from app.scheduler.timers import Timers
from app.services.games.roulette.service import RouletteService
from app.utils.helpers import now_kyiv

pytestmark = pytest.mark.asyncio


async def stop(scheduler):
    scheduler.shutdown()
    await asyncio.sleep(0)  # AsyncIOScheduler schedules shutdown on the next loop tick.


async def test_restart_reconciles_saved_timers_before_polling(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'jobs.db'}"
    previous = create_scheduler(url)
    previous.start(paused=True)
    past = now_kyiv() - timedelta(minutes=2)
    future = now_kyiv() + timedelta(hours=1)
    try:
        previous.add_job(jobs.broadcast_weather, "cron", hour=9, id="quote_of_day")
        previous.add_job("app.scheduler.jobs:deliver_reminder", "date", run_date=past,
                         id="reminder_7", args=[-1, 7, "overdue"])
        previous.add_job("app.scheduler.jobs:roulette_turn_timeout", "date", run_date=past,
                         args=[-4], id="roulette_turn_-4")
        previous.add_job("app.scheduler.jobs:roulette_turn_timeout", "date",
                         run_date=future, args=[-2], id="roulette_turn_-2")
    finally:
        await stop(previous)

    monkeypatch.setattr(reminders, "get_all_active_reminders", AsyncMock(return_value=[
        dict(id=7, chat_id=-1, text="overdue", run_at=past.isoformat()),
        dict(id=8, chat_id=-1, text="future", run_at=future.isoformat()),
    ]))
    deactivate = AsyncMock()
    monkeypatch.setattr(reminders, "deactivate_reminder", deactivate)
    monkeypatch.setattr(roulette, "get_all_active_roulettes", AsyncMock(return_value=[
        dict(chat_id=-3, phase="collecting", created_at=now_kyiv().isoformat()),
        dict(chat_id=-4, phase="playing", players=[], play_order=[{"id": 1}], results=[],
             shot_count=0, msg_id=5),
    ]))
    timeout = AsyncMock()
    bot = AsyncMock()
    scheduler = create_scheduler(url)
    timers = Timers(scheduler)
    try:
        service = RouletteService(bot, timers)
        monkeypatch.setattr(service, "turn_timeout", timeout)
        await start_scheduler(bot, timers, "07:30", service)
        bot.send_message.assert_awaited_once()
        deactivate.assert_awaited_once_with(7)
        timeout.assert_awaited_once_with(-4)
        assert {j.id for j in scheduler.get_jobs()} == {
            "electricity_refresh", "weather_broadcast", "birthday_check", "monthly_awards",
            "blackjack_history_cleanup", "cleanup_message_authors", "cat_affinity_decay", "weekly_stats",
            "home_decay", "home_weekly_reset", "reminder_8", "roulette_collect_-3",
        }
        assert scheduler.get_job("reminder_8").func is jobs.deliver_reminder
        assert scheduler.get_job("reminder_8").next_run_time == future
        timers.remove_reminder_job(8)
        timers.remove_reminder_job(8)
        assert scheduler.get_job("reminder_8") is None
    finally:
        await stop(scheduler)


async def test_executors_isolate_bots_and_do_not_leak_context(monkeypatch):
    monkeypatch.setattr(reminders, "deactivate_reminder", AsyncMock())
    schedulers = []
    bots = []
    events = []
    try:
        for chat_id in (1, 2):
            done = asyncio.Event()
            events.append(done)
            bot = Mock(send_message=AsyncMock(side_effect=lambda *a, event=done, **kw: event.set()))
            bots.append(bot)
            scheduler = AsyncIOScheduler()
            timers = Timers(scheduler)
            scheduler.add_executor(BotExecutor(JobContext(bot, RouletteService(bot, timers))))
            scheduler.start()
            schedulers.append(scheduler)
            await timers.schedule_reminder(5, chat_id, "<text>", now_kyiv())
        await asyncio.wait_for(asyncio.gather(*(e.wait() for e in events)), timeout=3)
        for chat_id, bot in enumerate(bots, 1):
            bot.send_message.assert_awaited_once()
            assert bot.send_message.await_args.args[0] == chat_id
            assert "&lt;text&gt;" in bot.send_message.await_args.args[1]
        assert current_job.get(None) is None
    finally:
        for scheduler in schedulers:
            await stop(scheduler)


async def test_unexpected_timer_store_errors_propagate():
    scheduler = Mock()
    scheduler.remove_job.side_effect = RuntimeError("store offline")
    with pytest.raises(RuntimeError, match="store offline"):
        Timers(scheduler).cancel_roulette_job(-1, "turn")


async def test_timers_due_while_paused_run_after_resume(monkeypatch):
    reminder_sent = asyncio.Event()
    turn_finished = asyncio.Event()
    monkeypatch.setattr(reminders, "deactivate_reminder", AsyncMock())
    bot = Mock(send_message=AsyncMock(side_effect=lambda *a, **kw: reminder_sent.set()))
    turn = AsyncMock(side_effect=lambda *a: turn_finished.set())
    monkeypatch.setattr(RouletteService, "turn_timeout", turn)
    scheduler = AsyncIOScheduler()
    timers = Timers(scheduler)
    scheduler.add_executor(BotExecutor(JobContext(bot, RouletteService(bot, timers))))
    scheduler.start(paused=True)
    try:
        await timers.schedule_reminder(1, -1, "due", now_kyiv() - timedelta(seconds=10))
        timers.schedule_roulette_turn(-2, -10, "1:0:2")
        bot.send_message.assert_not_awaited()
        turn.assert_not_awaited()
        scheduler.resume()
        await asyncio.wait_for(asyncio.gather(reminder_sent.wait(), turn_finished.wait()), 3)
        bot.send_message.assert_awaited_once()
        turn.assert_awaited_once_with(-2, "1:0:2")
    finally:
        await stop(scheduler)


@pytest.mark.parametrize("weather", [None, TimeoutError(), "x" * 3995])
async def test_power_summary_independent_of_weather(monkeypatch, weather):
    from app.scheduler import broadcasts
    from app.services import electricity
    from app.services.weather import handler

    monkeypatch.setattr(broadcasts.chats_repo, "get_all_active_chats",
                        AsyncMock(return_value=[{"chat_id": -1}, {"chat_id": -2}]))
    monkeypatch.setattr(broadcasts.settings_repo, "get_settings",
                        AsyncMock(side_effect=[{"weather_enabled": True}, {"weather_enabled": False}]))
    monkeypatch.setattr(broadcasts.weather_repo, "get_weather_cities",
                        AsyncMock(return_value=["Киев"] if weather else []))
    forecast = AsyncMock(side_effect=weather) if isinstance(weather, Exception) else AsyncMock(return_value=weather)
    monkeypatch.setattr(handler, "get_weather_for_chat", forecast)
    monkeypatch.setattr(electricity, "morning_summary", AsyncMock(return_value="⚡ график"))
    bot = AsyncMock()
    await broadcasts.broadcast_weather(bot)
    calls = bot.send_message.await_args_list
    assert sum("⚡ график" in call.args[1] for call in calls) == 1
    assert all(call.args[0] == -1 and len(call.args[1]) <= 4096 for call in calls)
    if isinstance(weather, str):
        assert len(calls) == 2
