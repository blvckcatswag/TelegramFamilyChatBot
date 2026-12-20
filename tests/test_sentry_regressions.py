import asyncio
from datetime import datetime
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage

from app.db import database, repositories as repo
from app.scheduler import jobs
from app.services.awards import handler as awards
from app.utils.helpers import KYIV_TZ

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("month", [11, 12])
async def test_postgres_award_bounds(monkeypatch, month):
    db = Mock(is_postgres=True, fetch=AsyncMock(return_value=[]))
    monkeypatch.setattr(database, "get_db", AsyncMock(return_value=db))
    for module, name in [
        (repo.reactions, "get_clown_reactions_top"),
        (repo.reactions, "get_reactions_received_top"),
        (repo.quotes, "get_quote_counts"),
        (repo.translator, "get_translator_top"),
    ]:
        monkeypatch.setattr(module, name, AsyncMock(return_value=[]))
    await awards.calculate_monthly_awards(-1, 2026, month)
    windows = [c.args[1:] for c in db.fetch.await_args_list if "created_at" in c.args[0]]
    end = (2026, 12) if month == 11 else (2027, 1)
    assert windows == [(-1, datetime(2026, month, 1, tzinfo=KYIV_TZ),
                         datetime(*end, 1, tzinfo=KYIV_TZ))] * 2


async def test_weekly_forbidden_skips_only_removed_chat(monkeypatch):
    bot = AsyncMock()
    monkeypatch.setattr(jobs, "_bot", bot)
    monkeypatch.setattr(repo.chats, "get_all_active_chats", AsyncMock(
        return_value=[{"chat_id": -1}, {"chat_id": -2}]))
    for module, name in [
        (repo.cactus, "get_cactus_top"),
        (repo.cat, "get_cat_top"),
        (repo.duels, "get_duel_top"),
    ]:
        monkeypatch.setattr(module, name, AsyncMock(return_value=[]))
    monkeypatch.setattr(repo.chats, "set_chat_active", AsyncMock())
    bot.send_message.side_effect = [
        TelegramForbiddenError(method=SendMessage(chat_id=-1, text="stats"),
                               message="bot was kicked"), None]
    await jobs.weekly_stats_job()
    repo.chats.set_chat_active.assert_awaited_once_with(-1, False)
    assert [c.args[0] for c in bot.send_message.await_args_list] == [-1, -2]


async def test_polling_waits_for_lock_and_releases_on_error(monkeypatch):
    import asyncpg
    from main import polling_lock

    acquired = asyncio.Event()
    waiting = asyncio.Event()
    started = asyncio.Event()

    async def acquire(sql, key):
        assert "pg_advisory_lock" in sql and key == 123
        waiting.set()
        await acquired.wait()

    conn = Mock(execute=AsyncMock(side_effect=acquire), close=AsyncMock())
    monkeypatch.setattr(asyncpg, "connect", AsyncMock(return_value=conn))

    async def worker():
        async with polling_lock("postgresql://test", 123):
            started.set()
            raise RuntimeError("worker failed")

    task = asyncio.create_task(worker())
    await asyncio.wait_for(waiting.wait(), 2)
    assert not started.is_set()
    acquired.set()
    with pytest.raises(RuntimeError, match="worker failed"):
        await task
    assert started.is_set()
    conn.close.assert_awaited_once()
    conn.remove_termination_listener.assert_called_once_with(
        conn.add_termination_listener.call_args.args[0])
