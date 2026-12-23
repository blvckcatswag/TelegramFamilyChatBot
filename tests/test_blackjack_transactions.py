import asyncio
import sqlite3

import asyncpg
import pytest
import pytest_asyncio

from app.db import database
from app.db.repositories import chats, users
from app.db.repositories import blackjack as accounts

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("integration_db")]
CHAT_ID, USER_ID_1, USER_ID_2 = -10, 11, 12


async def test_parallel_weekly_claims_credit_once():
    results = await asyncio.gather(*(accounts.claim_weekly_credits(-1, 2) for _ in range(4)))
    assert sum(r is True for r in results) == 1
    profile = await accounts.get_blackjack_profile(-1, 2)
    assert profile["balance"] == profile["max_balance"] == 10000


async def test_two_loans_cannot_spend_same_credits():
    await accounts.get_blackjack_profile(-1, 1)
    await accounts.get_blackjack_profile(-1, 2)
    results = await asyncio.gather(*(accounts.transfer_blackjack_credits(-1, 1, 2, 4000)
                                     for _ in range(2)))
    assert sorted(results) == [False, True]
    assert (await accounts.get_blackjack_profile(-1, 1))["balance"] == 1000
    assert (await accounts.get_blackjack_profile(-1, 2))["balance"] == 9000


async def test_failed_credit_rolls_back_debit():
    await accounts.get_blackjack_profile(-1, 1)
    db = await database.get_db()
    if db.is_postgres:
        await db.execute("ALTER TABLE BlackjackProfile ADD CONSTRAINT reject_credit CHECK (user_id <> 2)")
        error = asyncpg.CheckViolationError
    else:
        await db.execute("""CREATE TRIGGER fail_credit BEFORE INSERT ON BlackjackProfile
                            WHEN NEW.user_id = 2 BEGIN SELECT RAISE(ABORT, 'credit failed'); END""")
        error = sqlite3.IntegrityError
    with pytest.raises(error):
        await accounts.transfer_blackjack_credits(-1, 1, 2, 1000)
    assert (await accounts.get_blackjack_profile(-1, 1))["balance"] == 5000
    assert await db.fetchval("SELECT COUNT(*) FROM BlackjackProfile WHERE user_id=2") == 0


async def test_opposite_transfers_preserve_balances():
    for user in (1, 2):
        await accounts.get_blackjack_profile(-1, user)
    async with asyncio.timeout(10):
        results = await asyncio.gather(
            accounts.transfer_blackjack_credits(-1, 1, 2, 2500),
            accounts.transfer_blackjack_credits(-1, 2, 1, 2000),
        )
    assert results == [True, True]
    assert (await accounts.get_blackjack_profile(-1, 1))["balance"] == 4500
    assert (await accounts.get_blackjack_profile(-1, 2))["balance"] == 5500


@pytest_asyncio.fixture
async def setup_chat(integration_db):
    await chats.get_or_create_chat(CHAT_ID, "Test", USER_ID_1)
    await users.get_or_create_user(USER_ID_1, CHAT_ID, "user1", "Alice")
    await users.get_or_create_user(USER_ID_2, CHAT_ID, "user2", "Bob")


async def test_blackjack_profile_created(setup_chat):
    """Новый профиль создаётся с балансом 5000."""
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["balance"] == 5000
    assert profile["total_games"] == 0
    assert profile["wins"] == 0
    assert profile["losses"] == 0
    assert profile["draws"] == 0
    assert profile["max_balance"] == 5000


async def test_blackjack_win(setup_chat):
    """Победа увеличивает баланс на ставку."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    new_balance = await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, 100, "win")
    assert new_balance == 5100
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["wins"] == 1
    assert profile["total_games"] == 1
    assert profile["max_balance"] == 5100


async def test_blackjack_loss(setup_chat):
    """Поражение уменьшает баланс на ставку."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    new_balance = await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, -100, "loss")
    assert new_balance == 4900
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["losses"] == 1
    assert profile["total_games"] == 1


async def test_blackjack_draw(setup_chat):
    """Ничья не меняет баланс."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    new_balance = await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, 0, "draw")
    assert new_balance == 5000
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["draws"] == 1
    assert profile["total_games"] == 1


async def test_blackjack_balance_floor(setup_chat):
    """Баланс не уходит ниже нуля."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    new_balance = await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, -9999, "loss")
    assert new_balance == 0
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["balance"] == 0


async def test_weekly_credits_given(setup_chat):
    """Первый запрос недельных кредитов даёт True."""
    result = await accounts.claim_weekly_credits(CHAT_ID, USER_ID_1)
    assert result is True
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["balance"] == 10000  # 5000 + 5000


async def test_weekly_credits_cooldown(setup_chat):
    """Второй запрос в ту же неделю возвращает datetime следующего получения."""
    await accounts.claim_weekly_credits(CHAT_ID, USER_ID_1)
    result = await accounts.claim_weekly_credits(CHAT_ID, USER_ID_1)
    from datetime import datetime
    assert isinstance(result, datetime)
    profile = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert profile["balance"] == 10000  # не изменился после второго запроса


async def test_blackjack_top(setup_chat):
    """Топ возвращает пользователей отсортированных по балансу."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_2)
    await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, 500, "win")
    top = await accounts.get_blackjack_top(CHAT_ID, limit=5)
    assert len(top) == 2
    assert top[0]["balance"] >= top[1]["balance"]
    assert top[0]["user_id"] == USER_ID_1


async def test_blackjack_loan_transfer(setup_chat):
    """Трансфер кредитов между игроками работает."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)  # 5000
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_2)  # 5000

    ok = await accounts.transfer_blackjack_credits(CHAT_ID, USER_ID_1, USER_ID_2, 1000)
    assert ok is True

    p1 = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    p2 = await accounts.get_blackjack_profile(CHAT_ID, USER_ID_2)
    assert p1["balance"] == 4000
    assert p2["balance"] == 6000


async def test_blackjack_loan_insufficient_funds(setup_chat):
    """Трансфер не работает при недостатке средств."""
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    # Сначала обнулим баланс
    await accounts.update_blackjack_balance(CHAT_ID, USER_ID_1, -5000, "loss")

    ok = await accounts.transfer_blackjack_credits(CHAT_ID, USER_ID_1, USER_ID_2, 1000)
    assert ok is False


async def test_shared_round(monkeypatch):
    from app.services.games.blackjack import table_store, table
    from app.services.games.blackjack.service import InvalidMove
    from app.services.games.blackjack.table_handlers import render

    # Дилер 16 + 5, натуральный у первого, второй удваивает до 20.
    monkeypatch.setattr(table, "new_deck", lambda: ["5♠", "8♣", "2♥", "K♥", "A♣", "Q♥", "6♦", "J♥"])
    change = table_store.change
    await change(-1, 5, 0, "create", 1)
    await change(-1, 5, 1, "bet", 1, "<Alice>", 5000)
    assert not await accounts.transfer_blackjack_credits(-1, 1, 3, 1)
    for mid, version, action, uid in [(4, 2, "bet", 2), (5, 1, "bet", 2), (5, 2, "start", 2)]:
        with pytest.raises(InvalidMove):
            await change(-1, mid, version, action, uid, "Bob", 100)
    await change(-1, 5, 2, "bet", 2, "Bob", 100)
    await change(-1, 5, 3, "start", 1)
    restored = await table_store.lookup(-1)
    assert restored.turn.uid == 2
    assert "6♦" not in render(restored)[0]
    with pytest.raises(InvalidMove):
        await change(-1, 5, 4, "stand", 1)
    results = await asyncio.gather(*(change(-1, 5, 4, "double", 2) for _ in range(2)),
                                   return_exceptions=True)
    assert sum(isinstance(r, InvalidMove) for r in results) == 1
    result = await table_store.lookup(-1)
    assert "×2" in render(result)[0]
    assert result.totals == {"1": 7500, "2": -200}
    assert "&lt;Alice&gt;" in render(result)[0]
    assert (await accounts.get_blackjack_profile(-1, 1))["balance"] == 12500
    assert (await accounts.get_blackjack_profile(-1, 2))["balance"] == 4800
    again = await change(-1, 5, 5, "again", 2)
    assert again.totals == result.totals and not again.players


async def test_table_refunds_and_host(monkeypatch):
    from app.services.games.blackjack import table_store
    from app.services.games.blackjack.service import InvalidMove

    change = table_store.change
    await change(-1, 5, 0, "create", 1)
    await change(-1, 5, 1, "bet", 1, "А", 10)
    await change(-1, 5, 2, "bet", 2, "Б", 22)
    with pytest.raises(InvalidMove):
        await change(-1, 5, 3, "bet", 2, "Б", 5002)
    lobby = await change(-1, 5, 3, "leave", 1)
    assert lobby.host == 2
    monkeypatch.setattr(table_store, "time", type("Clock", (), {"time": lambda: lobby.deadline}))
    assert (await change(-1, 5, 4, "timeout")).phase == "closed"
    for uid in (1, 2):
        profile = await accounts.get_blackjack_profile(-1, uid)
        assert profile["balance"] == 5000 and not profile["total_games"]


async def test_solo_hold_and_natural():
    await accounts.get_blackjack_profile(-1, 1)
    assert await accounts.reserve_solo(-1, 1, 5000)
    assert not await accounts.transfer_blackjack_credits(-1, 1, 2, 1)
    await accounts.refund_solo()
    await accounts.refund_solo()
    assert await accounts.settle_solo(-1, 1, 5000, False, True, 7500, "win") == 12500


async def test_table_deadlines(monkeypatch):
    from app.services.games.blackjack import table_store, table

    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "7♦", "J♥"])
    change = table_store.change
    await change(-1, 8, 0, "create", 1)
    await change(-1, 8, 1, "bet", 1, "А", 10)
    lobby = await change(-1, 8, 2, "bet", 2, "Б", 22)
    now = lobby.deadline
    monkeypatch.setattr(table_store, "time", type("Clock", (), {"time": lambda: now}))
    for version, uid in [(3, 1), (4, 2)]:
        turn = await change(-1, 8, version, "timeout")
        assert turn.turn.uid == uid and turn.deadline == now + 30
        now = turn.deadline
    result = await change(-1, 8, 5, "timeout")
    assert result.totals == {"1": 10, "2": 0}


async def test_migration_cancels_solo_hold(setup_chat):
    await accounts.get_blackjack_profile(CHAT_ID, USER_ID_1)
    assert await accounts.reserve_solo(CHAT_ID, USER_ID_1, 5000)
    await accounts.claim_weekly_credits(CHAT_ID, USER_ID_1)
    await chats.migrate_chat(CHAT_ID, -100123)
    await accounts.refund_solo(CHAT_ID, USER_ID_1)
    profile = await accounts.get_blackjack_profile(-100123, USER_ID_1)
    assert profile["balance"] == profile["max_balance"] == 10000
    assert await accounts.reserve_solo(-100123, USER_ID_1, 100)


@pytest.mark.parametrize("migration", ["normal", "already_migrated", "failed"])
async def test_watch_continues_after_chat_migration(monkeypatch, migration):
    from unittest.mock import AsyncMock
    from aiogram.exceptions import TelegramMigrateToChat
    from aiogram.methods import EditMessageText
    from app.services.games.blackjack import table, table_handlers, table_store

    await chats.get_or_create_chat(-1, "Test", 1)
    await users.get_or_create_user(1, -1, "user1", "Alice")
    await users.get_or_create_user(2, -1, "user2", "Bob")
    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "7♦", "J♥"])
    change = table_store.change
    await change(-1, 8, 0, "create", 1)
    await change(-1, 8, 1, "bet", 1, "А", 10)
    await change(-1, 8, 2, "bet", 2, "Б", 22)
    turn = await change(-1, 8, 3, "start", 1)
    now = turn.deadline - 30
    new_chat = -100123
    clock = type("Clock", (), {"time": lambda: now})
    monkeypatch.setattr(table_store, "time", clock)
    monkeypatch.setattr(table_handlers, "time", clock)
    monkeypatch.setattr(table_handlers, "retry_at", {})
    monkeypatch.setattr(table_handlers, "asyncio", type("Loop", (), {
        "sleep": AsyncMock(side_effect=asyncio.CancelledError)
    }))
    bot = AsyncMock()

    async def migrate(*args, **kwargs):
        if kwargs["chat_id"] == -1:
            if migration == "already_migrated":
                await chats.migrate_chat(-1, new_chat)
            raise TelegramMigrateToChat(
                method=EditMessageText(chat_id=-1, message_id=8, text="test"),
                message="migrated", migrate_to_chat_id=new_chat,
            )
        return True

    bot.edit_message_text.side_effect = migrate

    async def tick():
        with pytest.raises(asyncio.CancelledError):
            await table_handlers.watch(bot)

    if migration == "failed":
        monkeypatch.setattr(chats, "migrate_chat", AsyncMock(side_effect=RuntimeError))
        await change(-2, 9, 0, "create", 3)
        pending = sorted(await table_store.pending(), key=lambda row: -row["chat_id"])
        with monkeypatch.context() as patch:
            patch.setattr(table_store, "pending", AsyncMock(return_value=pending))
            await tick()
        assert bot.edit_message_text.await_args.kwargs["chat_id"] == -2
        assert not await table_store.pending()
        now += 30
        await tick()
        assert (await table_store.lookup(-1)).version > turn.version
        return

    await tick()
    assert await table_store.lookup(-1) is None
    assert (await table_store.lookup(new_chat)).version == turn.version
    for uid, stake in ((1, 10), (2, 22)):
        assert (await accounts.get_blackjack_profile(new_chat, uid))["balance"] == 5000 - stake
    now += 10
    await tick()
    assert bot.edit_message_text.await_args.kwargs["chat_id"] == new_chat
    restored = await table_store.lookup(new_chat)
    assert restored.deadline == now + 30
    assert not await table_store.pending()
    for _ in range(2):
        now += 30
        await tick()
    result = await table_store.lookup(new_chat)
    assert result.phase == "result"
    profiles = [await accounts.get_blackjack_profile(new_chat, p.uid) for p in result.players]
    for p, profile in zip(result.players, profiles):
        assert profile["total_games"] == 1
        assert profile["balance"] == 5000 + p.delta
    now += 60
    await tick()
    assert [await accounts.get_blackjack_profile(new_chat, p.uid) for p in result.players] == profiles


async def test_record_on_reduced_and_refunded_stakes():
    from app.services.games.blackjack.table_store import change

    await change(-1, 5, 0, "create", 1)
    await change(-1, 5, 1, "bet", 1, "A", 5000)
    await accounts.claim_weekly_credits(-1, 1)
    await change(-1, 5, 2, "bet", 1, "A", 100)
    assert (await accounts.get_blackjack_profile(-1, 1))["max_balance"] == 9900
    await change(-1, 5, 3, "leave", 1)
    assert (await accounts.get_blackjack_profile(-1, 1))["max_balance"] == 10000
    await accounts.get_blackjack_profile(-1, 2)
    assert await accounts.reserve_solo(-1, 2, 5000)
    await accounts.claim_weekly_credits(-1, 2)
    await accounts.refund_solo(-1, 2)
    assert (await accounts.get_blackjack_profile(-1, 2))["max_balance"] == 10000


@pytest.mark.parametrize("reason", ["message to edit not found", "message can't be edited", "chat not found", "MESSAGE_ID_INVALID", "forbidden"])
async def test_turn_after_rate_limit(monkeypatch, reason):
    from unittest.mock import AsyncMock
    from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest, TelegramForbiddenError
    from aiogram.methods import EditMessageText
    from app.services.games.blackjack import table_store, table, table_handlers

    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "7♦", "J♥"])
    change = table_store.change
    await change(-1, 8, 0, "create", 1)
    await change(-1, 8, 1, "bet", 1, "А", 10)
    await change(-1, 8, 2, "bet", 2, "Б", 22)
    turn = await change(-1, 8, 3, "start", 1)
    now = turn.deadline - 30
    clock = type("Clock", (), {"time": lambda: now})
    monkeypatch.setattr(table_store, "time", clock)
    monkeypatch.setattr(table_handlers, "time", clock)
    monkeypatch.setattr(table_handlers, "retry_at", {})
    bot = AsyncMock()
    method = EditMessageText(chat_id=-1, message_id=8, text="test")
    failure = TelegramForbiddenError if reason == "forbidden" else TelegramBadRequest
    bot.edit_message_text.side_effect = [
        TelegramRetryAfter(method=method, message="limit", retry_after=60),
        True, True, failure(method=method, message=reason), failure(method=method, message=reason),
    ]
    await table_handlers.publish(bot, -1, turn)
    now += 40
    await table_handlers.publish(bot, -1, turn)
    assert bot.edit_message_text.await_count == 1
    now += 20
    monkeypatch.setattr(table_handlers, "asyncio", type("Loop", (), {
        "sleep": AsyncMock(side_effect=asyncio.CancelledError)
    }))
    with pytest.raises(asyncio.CancelledError):
        await table_handlers.watch(bot)
    restored = await table_store.lookup(-1)
    assert restored.turn.uid == 1 and restored.deadline == now + 30
    now += 5
    await table_handlers.publish(bot, -1, restored)
    assert (await table_store.lookup(-1)).deadline == restored.deadline
    second = await change(-1, 8, 4, "stand", 1)
    assert not await table_handlers.publish(bot, -1, second)
    if reason == "MESSAGE_ID_INVALID":
        assert (await table_store.lookup(-1)).deadline == second.deadline
        replacement = await change(-1, 8, second.version, "replace", replacement_mid=9)
        bot.edit_message_text.side_effect = None
        assert await table_handlers.publish(bot, -1, replacement)
        assert (await table_store.lookup(-1)).mid == 9
        assert bot.edit_message_text.await_args.kwargs["message_id"] == 9
    now += 30
    with pytest.raises(asyncio.CancelledError):
        await table_handlers.watch(bot)
    assert (await table_store.lookup(-1)).phase == "result"
    assert not await table_store.pending()


async def test_disabled_games_refund_lobby_on_deadline(setup_chat, monkeypatch):
    from app.db.repositories import settings
    from app.services.games.blackjack import table_store
    from app.services.games.blackjack.service import InvalidMove

    await settings.get_settings(CHAT_ID)
    change = table_store.change
    await change(CHAT_ID, 8, 0, "create", USER_ID_1)
    await change(CHAT_ID, 8, 1, "bet", USER_ID_1, "А", 10)
    lobby = await change(CHAT_ID, 8, 2, "bet", USER_ID_2, "Б", 22)
    await settings.update_setting(CHAT_ID, "games_enabled", False)
    with pytest.raises(InvalidMove):
        await change(CHAT_ID, 8, 3, "start", USER_ID_1)
    monkeypatch.setattr(table_store, "time", type("Clock", (), {"time": lambda: lobby.deadline}))
    closed = await change(CHAT_ID, 8, 3, "timeout")
    assert closed.phase == "closed" and closed.rounds == 0
    for uid in (USER_ID_1, USER_ID_2):
        profile = await accounts.get_blackjack_profile(CHAT_ID, uid)
        assert profile["balance"] == 5000 and profile["total_games"] == 0


async def test_network_failures_keep_turn_pending(monkeypatch):
    from unittest.mock import AsyncMock
    from aiogram.exceptions import TelegramNetworkError
    from aiogram.methods import EditMessageText
    from app.services.games.blackjack import table_store, table, table_handlers

    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "7♦", "J♥"])
    change = table_store.change
    await change(-1, 8, 0, "create", 1)
    await change(-1, 8, 1, "bet", 1, "А", 10)
    await change(-1, 8, 2, "bet", 2, "Б", 22)
    turn = await change(-1, 8, 3, "start", 1)
    now = turn.deadline - 30
    clock = type("Clock", (), {"time": lambda: now})
    monkeypatch.setattr(table_store, "time", clock)
    monkeypatch.setattr(table_handlers, "time", clock)
    monkeypatch.setattr(table_handlers, "retry_at", {})
    bot = AsyncMock()
    method = EditMessageText(chat_id=-1, message_id=8, text="test")
    bot.edit_message_text.side_effect = [
        TelegramNetworkError(method=method, message="offline"),
        TelegramNetworkError(method=method, message="offline"),
        True,
    ]
    monkeypatch.setattr(table_handlers, "asyncio", type("Loop", (), {
        "sleep": AsyncMock(side_effect=asyncio.CancelledError)
    }))
    for seconds in (0, 30, 60):
        now = turn.deadline - 30 + seconds
        with pytest.raises(asyncio.CancelledError):
            await table_handlers.watch(bot)
    restored = await table_store.lookup(-1)
    assert restored.turn.uid == 1 and restored.deadline == now + 30
    assert not await table_store.pending()


async def test_first_lobby_and_rematch_windows_after_retry(monkeypatch):
    from unittest.mock import AsyncMock
    from aiogram.exceptions import TelegramRetryAfter
    from aiogram.methods import EditMessageText
    from app.services.games.blackjack import table_store, table, table_handlers

    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "A♦", "J♥"])
    now = 1000
    clock = type("Clock", (), {"time": lambda: now})
    monkeypatch.setattr(table_store, "time", clock)
    monkeypatch.setattr(table_handlers, "time", clock)
    monkeypatch.setattr(table_handlers, "retry_at", {})
    monkeypatch.setattr(table_handlers, "asyncio", type("Loop", (), {
        "sleep": AsyncMock(side_effect=asyncio.CancelledError)
    }))
    bot = AsyncMock()
    method = EditMessageText(chat_id=-1, message_id=8, text="test")

    async def retry(state):
        nonlocal now
        bot.edit_message_text.side_effect = [
            TelegramRetryAfter(method=method, message="limit", retry_after=60), True, True,
        ]
        await table_handlers.publish(bot, -1, state)
        now += 60
        with pytest.raises(asyncio.CancelledError):
            await table_handlers.watch(bot)
        restored = await table_store.lookup(-1)
        assert restored.phase == state.phase and restored.deadline == now + 60
        now += 10
        await table_handlers.publish(bot, -1, restored)
        assert (await table_store.lookup(-1)).deadline == restored.deadline

    change = table_store.change
    await retry(await change(-1, 8, 0, "create", 1))
    await change(-1, 8, 1, "bet", 1, "А", 10)
    await change(-1, 8, 2, "bet", 2, "Б", 22)
    result = await change(-1, 8, 3, "start", 1)
    assert result.phase == "result"
    await retry(result)
    await retry(await change(-1, 8, 4, "again", 1))
    deadline = (await table_store.lookup(-1)).deadline
    await change(-1, 8, 5, "bet", 2, "Б", 22)
    empty = await change(-1, 8, 6, "leave", 2)
    bot.edit_message_text.side_effect = None
    await table_handlers.publish(bot, -1, empty)
    assert (await table_store.lookup(-1)).deadline == deadline
    now = deadline - 1
    late = await change(-1, 8, 7, "bet", 2, "Б", 22)
    await table_handlers.publish(bot, -1, late)
    assert "с открытия лобби" in table_handlers.render(late)[0]
    assert (await table_store.lookup(-1)).deadline == deadline
    now = deadline
    with pytest.raises(asyncio.CancelledError):
        await table_handlers.watch(bot)
    assert (await table_store.lookup(-1)).phase == "closed"
    assert (await accounts.get_blackjack_profile(-1, 2))["balance"] == 4978


async def test_timeout_settles_large_balance_once(monkeypatch):
    from app.services.games.blackjack import table_store, table
    from app.services.games.blackjack.service import InvalidMove

    db = await database.get_db()
    await accounts.get_blackjack_profile(-1, 1)
    await db.execute("UPDATE BlackjackProfile SET balance=2140000000 WHERE chat_id=-1 AND user_id=1")
    monkeypatch.setattr(table, "new_deck", lambda: ["7♠", "K♣", "8♥", "K♥", "7♦", "J♥"])
    change = table_store.change
    await change(-1, 8, 0, "create", 1)
    await change(-1, 8, 1, "bet", 1, "А", 10_000_000)
    await change(-1, 8, 2, "bet", 2, "Б", 22)
    await change(-1, 8, 3, "start", 1)
    turn = await change(-1, 8, 4, "stand", 1)
    monkeypatch.setattr(table_store, "time", type("Clock", (), {"time": lambda: turn.deadline}))
    assert (await change(-1, 8, 5, "timeout")).phase == "result"
    with pytest.raises(InvalidMove):
        await change(-1, 8, 5, "timeout")
    winner = await accounts.get_blackjack_profile(-1, 1)
    assert winner["balance"] == winner["max_balance"] == 2_150_000_000
    assert winner["total_games"] == winner["wins"] == 1
    assert (await accounts.get_blackjack_profile(-1, 2))["total_games"] == 1
    assert await accounts.transfer_blackjack_credits(-1, 1, 3, 2_150_000_000)
    assert (await accounts.get_blackjack_profile(-1, 3))["balance"] == 2_150_000_000


@pytest.mark.parametrize("closed", [False, True])
async def test_migration_conflicting_tables(closed):
    from app.services.games.blackjack import table_store

    db = await database.get_db()
    for chat, amount in ((-1, 100), (-2, 200)):
        await chats.get_or_create_chat(chat)
        await users.get_or_create_user(1, chat, "alice", "Alice")
        await accounts.get_blackjack_profile(chat, 1)
        await accounts.update_blackjack_balance(chat, 1, amount, "win")
        await db.execute(
            "UPDATE BlackjackProfile SET last_weekly=$1 WHERE chat_id=$2 AND user_id=1",
            "2026-01-02" if chat == -1 else "2026-01-01", chat,
        )
        await table_store.change(chat, amount, 0, "create", 1)
        await table_store.change(chat, amount, 1, "bet", 1, "Alice", amount)
    await table_store.change(-1, 100, 2, "bet", 2, "Bob", 22)
    if closed:
        await table_store.change(-2, 200, 2, "leave", 1)
    for _ in range(2):
        await chats.migrate_chat(-1, -2)
    assert await table_store.lookup(-1) is None
    assert (await table_store.lookup(-2)).mid == (100 if closed else 200)
    profile = await accounts.get_blackjack_profile(-2, 1)
    assert profile["balance"] == (5200 if closed else 5100)
    assert profile["max_balance"] == 5200
    assert profile["last_weekly"] == "2026-01-02"
    assert profile["wins"] == profile["total_games"] == 2
    assert (await accounts.get_blackjack_profile(-2, 2))["balance"] == (4978 if closed else 5000)
    assert await db.fetchval(
        "SELECT SUM(points) FROM GameMonth WHERE chat_id=-2 AND kind='blackjack_profit'"
    ) == 300


@pytest.mark.parametrize("stake", [1000, 5000])
@pytest.mark.parametrize("mode", ["table", "solo", "both"])
async def test_migration_reservation_coverage(stake, mode):
    from app.services.games.blackjack import table_store

    for chat in (-1, -2):
        await chats.get_or_create_chat(chat)
        await accounts.get_blackjack_profile(chat, 1)
    await accounts.update_blackjack_balance(-1, 1, -4000, "loss")
    amount = stake // 2 if mode == "both" else stake
    if mode != "table":
        assert await accounts.reserve_solo(-2, 1, amount)
    if mode != "solo":
        await table_store.change(-2, 9, 0, "create", 1)
        await table_store.change(-2, 9, 1, "bet", 1, "Alice", amount)
        await table_store.change(-2, 9, 2, "bet", 2, "Bob", 22)
    for _ in range(2):
        await chats.migrate_chat(-1, -2)
    if stake == 1000:
        assert (await accounts.get_blackjack_profile(-2, 1))["balance"] == 0
        if mode != "table":
            await accounts.settle_solo(-2, 1, amount, False, False, 0, "draw")
        if mode != "solo":
            await table_store.change(-2, 9, 3, "leave", 1)
    else:
        assert await table_store.lookup(-2) is None
        if mode != "solo":
            assert (await accounts.get_blackjack_profile(-2, 2))["balance"] == 5000
        with pytest.raises(accounts.InsufficientFunds):
            await accounts.settle_solo(-2, 1, amount, False, False, 0, "draw")
    await accounts.refund_solo()
    assert (await accounts.get_blackjack_profile(-2, 1))["balance"] == 1000


@pytest.mark.parametrize("new_owner, duplicate", [(False, True), (True, False), (True, True)])
async def test_migration_preserves_single_owner(new_owner, duplicate):
    from app.services.access import AccessPolicy

    for chat in (-1, -2):
        await chats.get_or_create_chat(chat)
    await users.get_or_create_user(1, -1)
    assert await users.assign_owner(-1, 1)
    if duplicate:
        await users.get_or_create_user(1, -2)
    if new_owner:
        await users.get_or_create_user(2, -2)
        assert await users.assign_owner(-2, 2)
    policy = AccessPolicy(0, users)
    db = await database.get_db()
    for _ in range(2):
        await chats.migrate_chat(-1, -2)
        assert await policy.can_manage_chat(1, -2) == (not new_owner)
        assert await policy.can_manage_chat(2, -2) == new_owner
        assert await db.fetchval("SELECT owner_user_id FROM Chat WHERE chat_id=-2") == (2 if new_owner else 1)


@pytest.mark.parametrize("action", ["hit", "refresh", "stand"])
async def test_migration_cancels_live_solo(monkeypatch, action):
    from unittest.mock import AsyncMock
    from app.services.games.blackjack.service import BlackjackService, InvalidMove

    key = (-2, 1)
    for chat in (-1, -2):
        await chats.get_or_create_chat(chat)
    await accounts.update_blackjack_balance(-1, 1, -4000, "loss")
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    service.shoes[key] = ["5♠"] * 80
    service.open(key, 42)
    try:
        await service.move(key, 42, "stake", 5000)
        assert (await accounts.get_blackjack_profile(*key))["balance"] == 0
        timer = service.sessions[key].timer
        if action == "stand":
            settle = accounts.settle_solo

            async def migrate_before_settlement(*args):
                await chats.migrate_chat(-1, -2)
                return await settle(*args)

            monkeypatch.setattr(accounts, "settle_solo", migrate_before_settlement)
        else:
            await chats.migrate_chat(-1, -2)
        if action == "refresh":
            with service.updating_display(key, 42):
                pass
            timer = service.sessions[key].timer
        with pytest.raises(InvalidMove, match="отменена.* /blackjack"):
            await service.move(key, 42, "hit" if action == "refresh" else action)
        await asyncio.sleep(0)
        assert timer.cancelled()
        assert service.reserve(key, 43)
        service.open(key, 43)
        service.release(key)
        profile = await accounts.get_blackjack_profile(*key)
        assert profile["balance"] == 1000
        assert profile["total_games"] == profile["losses"] == 1
    finally:
        await service.close()


async def test_double_loses_funding_but_keeps_reservation(monkeypatch):
    from unittest.mock import AsyncMock
    from app.services.games.blackjack.service import BlackjackService

    key = (-2, 1)
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    service.shoes[key] = ["5♠"] * 80
    service.open(key, 42)
    try:
        await service.move(key, 42, "stake", 2500)
        settle = accounts.settle_solo

        async def spend_before_settlement(*args):
            assert await accounts.transfer_blackjack_credits(*key, 2, 2500)
            return await settle(*args)

        with monkeypatch.context() as patch:
            patch.setattr(accounts, "settle_solo", spend_before_settlement)
            with pytest.raises(accounts.InsufficientFunds):
                await service.move(key, 42, "double")
        game, result, balance = await service.move(key, 42, "stand")
        assert not game.doubled and result.outcome == "loss" and balance == 0
    finally:
        await service.close()


@pytest.mark.parametrize("transfer_chats", [(-1,), (-2,), (-1, -2)])
async def test_migration_transfer_created_profiles(transfer_chats):
    from app.services.games.blackjack import table_store

    for chat in (-1, -2):
        await chats.get_or_create_chat(chat)
        await accounts.get_blackjack_profile(chat, 2)
        if chat not in transfer_chats:
            await accounts.update_blackjack_balance(chat, 1, -4000, "loss")
        for amount in (100, 200):
            assert await accounts.transfer_blackjack_credits(chat, 2, 1, amount)
        expected = 300 if chat in transfer_chats else 1300
        assert (await accounts.get_blackjack_profile(chat, 1))["balance"] == expected

    await table_store.change(-2, 9, 0, "create", 1)
    await table_store.change(-2, 9, 1, "bet", 1, "Alice", 300)
    expected = 600 if len(transfer_chats) == 2 else 1600
    for _ in range(2):
        await chats.migrate_chat(-1, -2)
        assert (await accounts.get_blackjack_profile(-2, 1))["balance"] == expected - 300
    await table_store.change(-2, 9, 2, "leave", 1)
    assert (await accounts.get_blackjack_profile(-2, 1))["balance"] == expected
    await chats.get_or_create_chat(-3)
    await accounts.get_blackjack_profile(-3, 1)
    await chats.migrate_chat(-2, -3)
    if len(transfer_chats) == 2:
        expected += 5000
    assert (await accounts.get_blackjack_profile(-3, 1))["balance"] == expected


async def test_migration_legacy_starting_credit(integration_db):
    db = await database.get_db()
    await accounts.get_blackjack_profile(-1, 1)
    await db.execute("ALTER TABLE BlackjackProfile DROP COLUMN received_start")
    for uid in (2, 3):
        await database.close_db()
        await database.init_db(integration_db)
        assert await accounts.transfer_blackjack_credits(-1, 1, uid, 100)
    db = await database.get_db()
    rows = await db.fetch("SELECT received_start FROM BlackjackProfile ORDER BY user_id")
    assert [bool(row["received_start"]) for row in rows] == [True, False, False]
