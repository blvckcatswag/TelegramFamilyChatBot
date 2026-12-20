import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Message, Update
from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, JobExecutionEvent
from apscheduler.schedulers.base import STATE_PAUSED, STATE_RUNNING

from app.bot.middleware import RegisterMiddleware, chats_repo
from app.services import health
from app.services.access import AccessPolicy
from app.services.power_report import summarize
from app.utils.helpers import now_kyiv


@pytest.mark.asyncio
@pytest.mark.parametrize("user,chat,kind,allowed", [
    (1, 1, "private", True), (1, -10, "supergroup", False),
    (2, 2, "private", False), (1, 2, "private", False),
])
async def test_private_health_without_registration(monkeypatch, user, chat, kind, allowed):
    dp = Dispatcher(access=AccessPolicy(1, AsyncMock()))
    monitor = health.install_health(dp, Mock(state=STATE_RUNNING))
    dp.message.middleware(RegisterMiddleware())
    registration = AsyncMock(side_effect=AssertionError("registration must be skipped"))
    monkeypatch.setattr(chats_repo, "is_chat_banned", registration)
    db = AsyncMock(side_effect=RuntimeError("private database URL"))
    monkeypatch.setattr(health, "get_db", db)
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    event = Update.model_validate({"update_id": 1, "message": {
        "date": 1, "message_id": 1, "text": "/health",
        "from": {"id": user, "first_name": "Test", "is_bot": False},
        "chat": {"id": chat, "type": kind},
    }})
    async with Bot("123:test") as bot:
        await dp.feed_update(bot, event)
    assert monitor.total == 1
    registration.assert_not_awaited()
    assert db.await_count == answer.await_count == int(allowed)
    if allowed:
        text = answer.await_args.args[0]
        assert "БД · недоступна" in text and "private database URL" not in text


@pytest.mark.asyncio
async def test_database_timeout_and_latency(monkeypatch):
    db = Mock(is_postgres=True, fetchval=AsyncMock(return_value=1))
    monkeypatch.setattr(health, "get_db", AsyncMock(return_value=db))
    assert "PostgreSQL" in await health.database_status()
    db.fetchval.assert_awaited_once_with("SELECT 1")
    monkeypatch.setattr(health, "DB_TIMEOUT", 0.01)

    async def blocked(_):
        await asyncio.Event().wait()
    db.fetchval = blocked
    assert "превышено" in await health.database_status()


@pytest.mark.asyncio
async def test_metrics_bounded_and_preserve_exceptions(monkeypatch):
    monitor = health.Health(Mock(state=STATE_PAUSED))
    monkeypatch.setattr(health, "database_status", AsyncMock(return_value="ok"))
    with pytest.raises(ValueError):
        await monitor.measure(AsyncMock(side_effect=ValueError), None, {})
    async def handle(event, data):
        return 42
    for _ in range(1000):
        assert await monitor.measure(handle, None, {}) == 42
    assert (monitor.total, monitor.errors, len(monitor.samples)) == (1001, 1, 1000)
    text = await monitor.status()
    assert "0.10%" in text and "на паузе" in text and "p95" in text


def test_power_summary_tracks_partial_success_and_failure():
    now = now_kyiv()
    cities = {"od": ("Одесса", "a", None), "pl": ("Полтава", "b", None)}
    def result(slots, age=0):
        return "", {"operator": {"updated_at": (now - timedelta(minutes=age)).isoformat(),
                                 "stale": False},
                    "group": {"state": "on", "plan_status": "applies", "today": slots}}
    cache = {"summary": {}, ("a", "1"): result([]), ("b", "1"): result([1]),
             ("b", "2"): result([1], 46)}
    report = summarize(cache, cities, 1, now)
    monitor = health.Health(Mock())
    assert not monitor.checked
    monitor.on_job(JobExecutionEvent(EVENT_JOB_EXECUTED, "electricity_refresh", "default",
                                     now, retval=report))
    assert report.fresh == 1
    lines = " ".join(monitor.power_lines())
    assert "пустой график" in lines and "устарело" in lines and "Ошибок" in lines
    last_success = monitor.fresh
    monitor.on_job(JobExecutionEvent(EVENT_JOB_ERROR, "electricity_refresh", "default", now))
    assert monitor.fresh == last_success and monitor.report is None
