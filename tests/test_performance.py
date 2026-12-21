from collections import deque
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import GetUpdates, SendMessage
from aiogram.types import CallbackQuery, User
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app import diagnostics as diag
from app.bot import middleware
from app.db.database import Database
from app.scheduler.runtime import setup_cron_jobs
from app.utils.helpers import now_kyiv


def test_refresh_every_five_minutes():
    scheduler = AsyncIOScheduler(timezone=now_kyiv().tzinfo)
    setup_cron_jobs(scheduler, "09:00")
    job = scheduler.get_job("electricity_refresh")
    start = now_kyiv().replace(hour=11, minute=33, second=0, microsecond=0)
    first = job.trigger.get_next_fire_time(None, start)
    assert first == start + timedelta(minutes=2)
    assert job.trigger.get_next_fire_time(first, first) == first + timedelta(minutes=5)
    assert job.max_instances == 1 and job.coalesce


def button():
    return CallbackQuery(id="1", chat_instance="2", data="bj:stake:987654",
                         from_user=User(id=3, first_name="private", is_bot=False))


@pytest.mark.asyncio
async def test_throttled_button_answers_without_extending_limit(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(middleware, "monotonic", Mock(side_effect=[0, 3.2, 4, 5]))
    limiter = middleware.RateLimitMiddleware(limit=1, window=5)
    run = AsyncMock(return_value=True)
    event = button()
    assert await limiter(run, event, {})
    assert not await limiter(run, event, {})
    assert "2 с" in answer.await_args.args[0]
    answer.side_effect = TelegramBadRequest(method=event, message="expired")
    assert not await limiter(run, event, {})
    assert await limiter(run, event, {})
    assert run.await_count == 2


@pytest.fixture
def timings(monkeypatch):
    monkeypatch.setattr(diag, "samples", {k: deque(maxlen=1000) for k in diag.LIMIT_MS})
    monkeypatch.setattr(diag, "monotonic", Mock(side_effect=range(0, 100, 2)))
    return diag.samples


@pytest.mark.asyncio
async def test_request_latency_excludes_long_poll_and_payload(timings, monkeypatch, caplog):
    bot = Bot("123:test")
    bot.session.middleware(diag.measure_telegram)
    monkeypatch.setattr(bot.session, "make_request", AsyncMock(return_value=True))
    await bot(GetUpdates())
    await bot(SendMessage(chat_id=4, text="private"))
    assert list(timings["Telegram"]) == [("SendMessage", 2000)]
    db = Database()
    await db.connect("sqlite:///:memory:")
    try:
        assert await db.fetchval("SELECT $1", "private") == "private"
    finally:
        await db.close()
    assert len(timings["БД"]) == 1
    report = " ".join(diag.timing_lines()) + caplog.text
    assert "fetchval" in report and "SendMessage" in report and "медленных 1 из 1" in report
    assert "private" not in report and "SELECT" not in report


@pytest.mark.asyncio
async def test_action_metrics_preserve_errors_and_hide_stake(timings, caplog):
    def play():
        pass
    play.__module__ = "app.services.games.blackjack.handlers"
    data = {"handler": SimpleNamespace(callback=play)}
    with pytest.raises(ValueError):
        await diag.measure_action(AsyncMock(side_effect=ValueError), button(), data)
    assert list(timings["Игры"]) == [("bj:stake", 2000)]
    assert "987654" not in caplog.text and "bj:stake" in caplog.text
    data = {"handler": SimpleNamespace(callback=button), "command": True}
    assert await diag.measure_action(AsyncMock(return_value=42), None, data) == 42
    assert len(timings["Команды"]) == 1
