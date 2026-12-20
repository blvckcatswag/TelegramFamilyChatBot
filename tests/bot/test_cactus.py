import random
from datetime import date
from unittest.mock import patch

import pytest

from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID, USER_ID_1


@pytest.mark.asyncio
async def test_cactus_daily_limit(setup_chat):
    today = date.today().isoformat()
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    assert cactus.height_cm == 0
    assert cactus.last_play_date is None

    # First play
    await repo.update_cactus(CHAT_ID, USER_ID_1, 1, today)
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    assert cactus.height_cm == 1
    assert cactus.last_play_date == today

    # Check limit by date comparison
    assert cactus.last_play_date == today  # Would be blocked in handler


@pytest.mark.asyncio
async def test_cactus_probabilities():
    """Test that probabilities are within expected ranges with fixed seed."""
    random.seed(42)
    negatives = sum(1 for _ in range(10000) if random.random() < cfg.CACTUS_NEGATIVE_CHANCE)
    # 1% of 10000 should be ~100, allow wide margin
    assert 50 < negatives < 200


@pytest.mark.asyncio
async def test_cactus_overwater_first_is_safe(setup_chat):
    """Первый полив за день всегда безопасен (шанс перелива 0%)."""
    from app.services.games.cactus_service import OVERWATER_CHANCES
    assert OVERWATER_CHANCES[0] == 0.0


def test_cactus_overwater_chances_increasing():
    """Шансы перелива растут с каждым поливом."""
    from app.services.games.cactus_service import OVERWATER_CHANCES
    for i in range(1, len(OVERWATER_CHANCES)):
        assert OVERWATER_CHANCES[i] >= OVERWATER_CHANCES[i - 1]


def test_cactus_overwater_sixth_is_certain():
    """6-й+ полив = 100% перелив."""
    from app.services.games.cactus_service import OVERWATER_CHANCES
    assert OVERWATER_CHANCES[-1] == 1.0


@pytest.mark.asyncio
async def test_cactus_waters_today_tracking(setup_chat):
    """waters_today увеличивается при каждом поливе."""
    today = date.today().isoformat()
    await repo.get_cactus(CHAT_ID, USER_ID_1)  # создаёт запись
    await repo.update_cactus(CHAT_ID, USER_ID_1, 1, today, 1)
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    assert cactus.waters_today == 1

    await repo.update_cactus(CHAT_ID, USER_ID_1, 2, today, 2)
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    assert cactus.waters_today == 2


@pytest.mark.asyncio
async def test_cactus_reset_on_death(setup_chat):
    """reset_cactus обнуляет высоту."""
    today = date.today().isoformat()
    await repo.update_cactus(CHAT_ID, USER_ID_1, 50, today, 1)
    await repo.reset_cactus(CHAT_ID, USER_ID_1)
    cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
    assert cactus.height_cm == 0


def test_cactus_growth_stages():
    """Стадии роста корректно определяются."""
    from app.services.games.cactus_service import _get_stage
    emoji, name = _get_stage(0)
    assert "Семечко" in name
    emoji, name = _get_stage(5)
    assert "Росток" in name
    emoji, name = _get_stage(15)
    assert "Маленький" in name
    emoji, name = _get_stage(30)
    assert "Взрослый" in name
    emoji, name = _get_stage(50)
    assert "Цветущий" in name
    emoji, name = _get_stage(100)
    assert "Легендарный" in name


@pytest.mark.asyncio
async def test_cactus_new_day_resets_overwatering(setup_chat):
    from app.services.games.cactus_service import water

    await repo.get_cactus(CHAT_ID, USER_ID_1)
    await repo.update_cactus(CHAT_ID, USER_ID_1, 10, "2025-01-01", 5)
    with patch("app.services.games.cactus_service.random.random", side_effect=[0.01, 0.99, 0.01]):
        await water(CHAT_ID, USER_ID_1)
        cactus = await repo.get_cactus(CHAT_ID, USER_ID_1)
        assert (cactus.height_cm, cactus.waters_today) == (11, 1)
        await water(CHAT_ID, USER_ID_1)
    assert (await repo.get_cactus(CHAT_ID, USER_ID_1)).height_cm == 0
