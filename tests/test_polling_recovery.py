"""No live Telegram token or PostgreSQL credentials required."""
import asyncio
import os
import sys
from unittest.mock import AsyncMock, Mock, call

import asyncpg
import pytest
from aiogram import Bot, Dispatcher

import main
from app import polling

URL = "postgresql://test"


def connection():
    return Mock(execute=AsyncMock(), close=AsyncMock())


@pytest.mark.asyncio
async def test_retries_connect_and_interrupted_lock(monkeypatch):
    first, second = connection(), connection()
    first.execute.side_effect = asyncpg.ConnectionDoesNotExistError()
    connect = AsyncMock(side_effect=[TimeoutError(), asyncpg.CannotConnectNowError(), first, second])
    monkeypatch.setattr(asyncpg, "connect", connect)
    sleep = AsyncMock()
    monkeypatch.setattr(polling.asyncio, "sleep", sleep)
    async with polling.polling_lock(URL, 123):
        first.terminate.assert_called_once()
        second.execute.assert_awaited_once_with("SELECT pg_advisory_lock($1::bigint)", 123)
    assert sleep.await_args_list == [call(1), call(2), call(4)]
    second.close.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("error, attempts", [
    (ConnectionRefusedError, 3),
    (asyncpg.InvalidPasswordError, 1),
])
async def test_persistent_failure_surfaces(monkeypatch, error, attempts):
    connect = AsyncMock(side_effect=error)
    monkeypatch.setattr(asyncpg, "connect", connect)
    monkeypatch.setattr(polling, "RETRY_DELAYS", (0, 0))
    with pytest.raises(error):
        async with polling.polling_lock(URL, 123):
            pytest.fail("must not poll without the lock")
    assert connect.await_count == attempts


@pytest.mark.asyncio
async def test_lost_session_stops_aiogram_before_restart(monkeypatch):
    conn = connection()
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=conn))
    dp = Dispatcher()
    bot = Bot("123:test")
    stopped = asyncio.Event()

    async def receive(**kwargs):
        try:
            conn.add_termination_listener.call_args.args[0](conn)
            await asyncio.Event().wait()
        finally:
            stopped.set()

    monkeypatch.setattr(dp, "_polling", receive)

    async def worker():
        async with polling.polling_lock(URL, bot.id):
            await main.poll_until_stopped(dp, bot)

    try:
        with pytest.raises(polling.PollingLockLost):
            await asyncio.wait_for(worker(), timeout=3)
        assert stopped.is_set()
        conn.close.assert_awaited_once()
        # A delayed notification after cleanup must not cancel another task.
        conn.add_termination_listener.call_args.args[0](conn)
        await asyncio.sleep(0)
    finally:
        await bot.session.close()


@pytest.mark.asyncio
async def test_shutdown_is_not_a_restart(monkeypatch):
    conn = connection()
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=conn))

    async def worker():
        async with polling.polling_lock(URL, 123):
            asyncio.current_task().cancel()
            await asyncio.sleep(0)

    with pytest.raises(asyncio.CancelledError):
        await asyncio.create_task(worker())
    conn.close.assert_awaited_once()


def test_restart_only_after_cleanup_and_reacquire(monkeypatch):
    conn, replacement = connection(), connection()
    bot = Mock(id=123, session=Mock(close=AsyncMock()))
    monkeypatch.setattr(main, "Bot", Mock(return_value=bot))
    monkeypatch.setattr(main, "BOT_TOKEN", "123:test")
    monkeypatch.setattr(main.cfg, "DATABASE_URL", URL)
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(side_effect=[conn, replacement]))
    monkeypatch.setattr(main, "init_db", AsyncMock())
    close = AsyncMock()
    monkeypatch.setattr(main, "close_db", close)

    async def run_bot(_bot):
        if not close.await_count:
            conn.add_termination_listener.call_args.args[0](conn)
            await asyncio.sleep(0)
        replacement.execute.assert_awaited_once()

    monkeypatch.setattr(main, "run_bot", run_bot)
    monkeypatch.setenv("BOT_LOCK_RESTARTS", "0")
    restart = Mock()
    monkeypatch.setattr(main.os, "execv", restart)
    main.run()
    close.assert_awaited_once()
    bot.session.close.assert_awaited_once()
    conn.close.assert_awaited_once()
    restart.assert_called_once_with(sys.executable, [sys.executable, *sys.argv])
    main.run()
    assert close.await_count == 2
    assert restart.call_count == 1
    assert os.environ["BOT_LOCK_RESTARTS"] == "1"


@pytest.mark.skipif(os.getenv("TEST_POLLING_POSTGRES") != "1", reason="requires CI PostgreSQL")
@pytest.mark.asyncio
async def test_postgres_handoff_after_disconnect(monkeypatch):
    # Only the disposable local service, never the application's DATABASE_URL.
    url = "postgresql://postgres:polling_test@127.0.0.1:5432/postgres"
    connect = asyncpg.connect
    sessions = []
    acquired = asyncio.Event()
    waiting = asyncio.Event()
    successor = asyncio.Event()

    async def track_connection(*args, **kwargs):
        conn = await connect(*args, **kwargs)
        sessions.append(conn)
        if len(sessions) == 2:
            waiting.set()
        return conn

    monkeypatch.setattr(asyncpg, "connect", track_connection)

    async def first():
        async with polling.polling_lock(url, 123):
            acquired.set()
            await asyncio.Event().wait()

    async def second():
        await acquired.wait()
        async with polling.polling_lock(url, 123):
            successor.set()

    workers = [asyncio.create_task(first()), asyncio.create_task(second())]
    try:
        async with asyncio.timeout(10):
            await waiting.wait()
            observer = await connect(url)
            try:
                while not await observer.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE pid=$1 "
                    "AND locktype='advisory' AND NOT granted)", sessions[1].get_server_pid(),
                ):
                    await asyncio.sleep(0.02)
                assert not successor.is_set()
                sessions[0].terminate()
                with pytest.raises(polling.PollingLockLost):
                    await workers[0]
                await workers[1]
                assert successor.is_set()
            finally:
                await observer.close()
    finally:
        for task in workers:
            task.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
