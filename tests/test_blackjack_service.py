import asyncio
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from app.services.games.blackjack.engine import BlackjackGame
from app.services.games.blackjack.service import BlackjackService, InvalidMove


@pytest_asyncio.fixture
async def service():
    accounts = AsyncMock()
    accounts.get_blackjack_profile.return_value = {"balance": 500}
    service = BlackjackService(accounts, AsyncMock())
    service.open((-1, 1), 42)
    try:
        yield service
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_reject_wrong_message_and_invalid_stakes(service):
    for message, stake in [(43, 100), (42, -1), (42, 0), (42, 101)]:
        with pytest.raises(InvalidMove):
            await service.move((-1, 1), message, "stake", stake)
    service.accounts.get_blackjack_profile.assert_not_awaited()
    assert not service.reserve((-1, 2), 42)
    assert service.reserve((-2, 1), 42)


@pytest.mark.asyncio
async def test_concurrent_settlement_runs_once(service):
    key = (-1, 1)
    service.sessions[key].game = BlackjackGame(100, ["K♠", "9♥"], ["J♣", "7♠"])
    started = asyncio.Event()
    release = asyncio.Event()

    async def settle(*args):
        started.set()
        await release.wait()
        return 600

    service.accounts.update_blackjack_balance.side_effect = settle
    first = asyncio.create_task(service.move(key, 42, "stand"))
    await asyncio.wait_for(started.wait(), timeout=2)
    try:
        with pytest.raises(InvalidMove):
            await service.move(key, 42, "stand")
    finally:
        release.set()
        await first
    with pytest.raises(InvalidMove):
        await service.move(key, 42, "stand")
    service.accounts.update_blackjack_balance.assert_awaited_once_with(-1, 1, 100, "win")


@pytest.mark.asyncio
async def test_denied_double_does_not_draw(service):
    key = (-1, 1)
    game = BlackjackGame(500, ["K♠", "9♥"], ["J♣", "7♠"])
    service.sessions[key].game = game
    with pytest.raises(InvalidMove):
        await service.move(key, 42, "double")
    assert service.sessions[key].game is game
    assert not game.doubled and len(game.player_hand) == 2
    service.accounts.update_blackjack_balance.assert_not_awaited()


@pytest.mark.asyncio
async def test_timeout_clears_only_its_round():
    callback = AsyncMock()
    service = BlackjackService(AsyncMock(), callback, timeout=0)
    service.open((1, 2), 3)
    await service.sessions[(1, 2)].timer
    callback.assert_awaited_once_with(1, 3)
    assert not service.sessions
    service.accounts.update_blackjack_balance.assert_not_awaited()
