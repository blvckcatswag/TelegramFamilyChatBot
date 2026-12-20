import random
from datetime import date
from unittest.mock import patch

import pytest

from app.db.database import get_db
from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID, USER_ID_1


@pytest.mark.asyncio
async def test_cat_daily_limit(setup_chat):
    today = date.today().isoformat()
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.mood_score == 0

    await repo.update_cat(CHAT_ID, USER_ID_1, 2, today)
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.mood_score == 2
    assert cat.last_play_date == today


@pytest.mark.asyncio
async def test_cat_probabilities():
    random.seed(42)
    results = {"positive": 0, "neutral": 0, "negative": 0}
    for _ in range(10000):
        r = random.random()
        if r < cfg.CAT_POSITIVE_CHANCE:
            results["positive"] += 1
        elif r < cfg.CAT_POSITIVE_CHANCE + cfg.CAT_NEUTRAL_CHANCE:
            results["neutral"] += 1
        else:
            results["negative"] += 1

    # 50% positive, 30% neutral, 20% negative — with margin
    assert 4500 < results["positive"] < 5500
    assert 2500 < results["neutral"] < 3500
    assert 1500 < results["negative"] < 2500


def test_cat_affinity_bar():
    """_affinity_bar возвращает корректные статусы."""
    from app.services.games.cat_service import _affinity_bar
    assert "обожает" in _affinity_bar(80)
    assert "доверяет" in _affinity_bar(55)
    assert "привыкает" in _affinity_bar(30)
    assert "настороженно" in _affinity_bar(19)
    assert "шипит" in _affinity_bar(10)


@pytest.mark.asyncio
async def test_cat_affinity_stored(setup_chat):
    """Привязанность сохраняется и читается из БД."""
    today = date.today().isoformat()
    await repo.get_cat(CHAT_ID, USER_ID_1)  # создаёт запись
    await repo.update_cat(CHAT_ID, USER_ID_1, 5, today, affinity=75,
                          action_field="last_feed_date", actions_today=1)
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.affinity == 75


@pytest.mark.asyncio
async def test_cat_affinity_clamped(setup_chat):
    """Привязанность не уходит выше 100 и ниже 0."""
    today = date.today().isoformat()
    await repo.get_cat(CHAT_ID, USER_ID_1)  # создаёт запись
    await repo.update_cat(CHAT_ID, USER_ID_1, 5, today, affinity=150,
                          action_field="last_feed_date", actions_today=1)
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.affinity == 100

    await repo.update_cat(CHAT_ID, USER_ID_1, 5, today, affinity=-10,
                          action_field="last_feed_date", actions_today=2)
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.affinity == 0


def test_cat_affinity_bonus_chance():
    """Высокая привязанность увеличивает positive_chance и уменьшает negative."""
    # affinity=100 → bonus=1.0
    positive_100 = cfg.CAT_POSITIVE_CHANCE + (1.0 * 0.15)
    negative_100 = max(0.05, cfg.CAT_NEGATIVE_CHANCE - (1.0 * 0.15))

    # affinity=0 → bonus=0
    positive_0 = cfg.CAT_POSITIVE_CHANCE + (0 * 0.15)
    negative_0 = max(0.05, cfg.CAT_NEGATIVE_CHANCE - (0 * 0.15))

    assert positive_100 > positive_0
    assert negative_100 < negative_0


@pytest.mark.asyncio
async def test_cat_decay_affinity(setup_chat):
    """decay_cat_affinity уменьшает привязанность для неактивных котов."""
    today = date.today().isoformat()
    await repo.get_cat(CHAT_ID, USER_ID_1)  # создаёт запись с affinity=25, actions_today=0
    # Установим affinity=50 но actions_today оставим 0 (как будто вчера не играли)
    db = await get_db()
    await db.execute(
        "UPDATE GameCat SET affinity=50, actions_today=0 WHERE chat_id=$1 AND user_id=$2",
        CHAT_ID, USER_ID_1,
    )
    count = await repo.decay_cat_affinity()
    assert count >= 1
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert cat.affinity == 49


@pytest.mark.asyncio
async def test_cat_zero_affinity_and_repeat(setup_chat):
    from app.services.games.cat_service import play_cat, CAT_FEED_COOLDOWN

    await repo.get_cat(CHAT_ID, USER_ID_1)
    await repo.update_cat(CHAT_ID, USER_ID_1, 10, "2025-01-01", affinity=0)
    with patch("app.services.games.cat_service.random.random", side_effect=[0.99, 0.99, 0.01]):
        await play_cat(CHAT_ID, USER_ID_1, "feed")
        assert await play_cat(CHAT_ID, USER_ID_1, "feed") == CAT_FEED_COOLDOWN
    cat = await repo.get_cat(CHAT_ID, USER_ID_1)
    assert (cat.affinity, cat.mood_score, cat.actions_today) == (2, 12, 1)
