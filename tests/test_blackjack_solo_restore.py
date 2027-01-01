import asyncio
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

from app.db import database
from app.db.repositories import blackjack as accounts
from app.db.repositories import chats
from app.models.games import MissingSoloReservation
from app.services.games.blackjack.service import BlackjackService, InvalidMove

KEY = (-10, 11)
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def solo(integration_db):
    await chats.get_or_create_chat(KEY[0])
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    service.open(KEY, 42, menu_id="menu")
    service.shoes[KEY] = ["5♣"] * 80 + ["2♣", "3♠", "10♣", "7♣", "6♣", "3♣"]
    try:
        await service.move(KEY, 42, "stake", 100)
        yield service
    finally:
        await service.close()


async def test_restored_hit_and_transfer_settle_once(solo):
    original = solo.sessions[KEY].game
    await solo.close()
    assert await accounts.refund_solo() == 0
    await solo.restore_solos()
    assert solo.sessions[KEY].game == original
    game, _, _ = await solo.move(KEY, 42, "hit", revision=original.revision)
    assert game.player_hand[-1] == "3♠"
    with pytest.raises(MissingSoloReservation):
        await accounts.refund_solo(*KEY, original.revision)
    await solo.resume(KEY, solo.offer(KEY)[0], AsyncMock(return_value=44))
    deadline = solo.sessions[KEY].deadline
    await solo.close()
    await solo.restore_solos()
    session = solo.sessions[KEY]
    assert session.game == game and session.message_id == 44 and session.menu_id == "menu"
    assert session.deadline == pytest.approx(deadline, abs=0.1)
    await solo.move(KEY, 44, "stand", revision=game.revision)
    with pytest.raises(InvalidMove):
        await solo.move(KEY, 44, "stand", revision=game.revision)
    assert not await accounts.active_solos()
    profile = await accounts.get_blackjack_profile(*KEY)
    assert profile["total_games"] == 1 and profile["balance"] == 4900


async def test_expired_ordinary_hand_refunds_once(solo):
    await solo.close()
    db = await database.get_db()
    await db.execute("UPDATE BlackjackSoloState SET deadline=0")
    await solo.restore_solos()
    with pytest.raises(InvalidMove):
        await solo.move(KEY, 42, "hit")
    await asyncio.wait_for(solo.sessions[KEY].timer, 2)
    await solo.restore_solos()
    assert not solo.sessions and await accounts.refund_solo() == 0
    solo.on_timeout.assert_awaited_once_with(KEY[0], 42)
    profile = await accounts.get_blackjack_profile(*KEY)
    assert profile["balance"] == 5000 and profile["total_games"] == 0
