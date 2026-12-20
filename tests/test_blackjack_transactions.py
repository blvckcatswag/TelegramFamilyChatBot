import asyncio
import sqlite3

import pytest
import pytest_asyncio

from app.db import database
from app.db.repositories import chats, users
from app.db.repositories import blackjack as accounts

pytestmark = pytest.mark.asyncio
CHAT_ID, USER_ID_1, USER_ID_2 = -10, 11, 12


@pytest_asyncio.fixture(autouse=True)
async def isolated_db(tmp_path):
    await database.init_db(f"sqlite:///{tmp_path / 'blackjack.db'}")
    try:
        yield
    finally:
        await database.close_db()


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
    await db.execute("""CREATE TRIGGER fail_credit BEFORE INSERT ON BlackjackProfile
                        WHEN NEW.user_id = 2 BEGIN SELECT RAISE(ABORT, 'credit failed'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="credit failed"):
        await accounts.transfer_blackjack_credits(-1, 1, 2, 1000)
    assert (await accounts.get_blackjack_profile(-1, 1))["balance"] == 5000

@pytest_asyncio.fixture
async def setup_chat():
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
