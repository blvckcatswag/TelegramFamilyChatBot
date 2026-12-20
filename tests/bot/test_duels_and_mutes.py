import random
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.db import repositories as repo
from app.config import settings as cfg
from app.utils.helpers import now_kyiv
from app.services.games.roulette.service import _apply_mute

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_duel_creation(setup_chat):
    winner_id = random.choice([USER_ID_1, USER_ID_2])
    duel_id = await repo.create_duel(CHAT_ID, USER_ID_1, USER_ID_2, winner_id, 30)
    assert duel_id is not None

    stats = await repo.get_duel_stats(CHAT_ID, winner_id)
    assert stats.wins == 1
    assert stats.total == 1


@pytest.mark.asyncio
async def test_roulette_mute_target_is_admin():
    bot = AsyncMock()
    member = MagicMock()
    member.status = "administrator"
    bot.get_chat_member.return_value = member

    result = await _apply_mute(bot, CHAT_ID, {"id": USER_ID_1, "name": "Alice"})

    assert "мут не применён" in result.lower()
    bot.restrict_chat_member.assert_not_called()


@pytest.mark.asyncio
async def test_roulette_mute_bot_not_admin():
    bot = AsyncMock()
    bot.get_chat_member.side_effect = Exception("no rights")
    bot.restrict_chat_member.side_effect = Exception("can't restrict")

    result = await _apply_mute(bot, CHAT_ID, {"id": USER_ID_1, "name": "Alice"})

    assert "не применён" in result


@pytest.mark.asyncio
async def test_roulette_mute_success(setup_chat):
    bot = AsyncMock()
    member = MagicMock()
    member.status = "member"
    bot.get_chat_member.return_value = member
    bot.restrict_chat_member.return_value = True

    with patch("app.db.repositories.mutes.get_active_mute_until", return_value=None), \
         patch("app.db.repositories.mutes.log_mute", return_value=None):
        result = await _apply_mute(bot, CHAT_ID, {"id": USER_ID_1, "name": "Alice"})

    assert "мут" in result
    assert str(cfg.ROULETTE_MUTE_MINUTES) in result


@pytest.mark.asyncio
async def test_duel_stats_both_players(setup_chat):
    """Статистика считается для обоих игроков."""
    await repo.create_duel(CHAT_ID, USER_ID_1, USER_ID_2, USER_ID_1, 30)
    await repo.create_duel(CHAT_ID, USER_ID_1, USER_ID_2, USER_ID_2, 30)

    stats1 = await repo.get_duel_stats(CHAT_ID, USER_ID_1)
    stats2 = await repo.get_duel_stats(CHAT_ID, USER_ID_2)
    assert stats1.wins == 1
    assert stats1.total == 2
    assert stats2.wins == 1
    assert stats2.total == 2


@pytest.mark.asyncio
async def test_mute_log_and_check(setup_chat):
    """log_mute и get_active_mute_until работают вместе."""
    mute_until = (now_kyiv() + timedelta(minutes=30)).isoformat()
    await repo.log_mute(CHAT_ID, USER_ID_1, "duel", mute_until)

    active = await repo.get_active_mute_until(CHAT_ID, USER_ID_1)
    assert active is not None

    is_muted = await repo.is_user_muted(CHAT_ID, USER_ID_1)
    assert is_muted is True


@pytest.mark.asyncio
async def test_mute_expired_not_active(setup_chat):
    """Истёкший мут не считается активным."""
    mute_until = (now_kyiv() - timedelta(minutes=5)).isoformat()
    await repo.log_mute(CHAT_ID, USER_ID_1, "duel", mute_until)

    is_muted = await repo.is_user_muted(CHAT_ID, USER_ID_1)
    assert is_muted is False
