import random

import pytest

from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_translator_logging(setup_chat):
    await repo.log_translator(CHAT_ID, USER_ID_1, "ясно")
    await repo.log_translator(CHAT_ID, USER_ID_1, "ок")
    await repo.log_translator(CHAT_ID, USER_ID_2, "ясно")

    top = await repo.get_translator_top(CHAT_ID)
    assert len(top) == 2
    assert top[0]["user_id"] == USER_ID_1
    assert top[0]["cnt"] == 2


@pytest.mark.asyncio
async def test_translator_probability():
    random.seed(42)
    triggered = sum(1 for _ in range(10000) if random.random() <= cfg.TRANSLATOR_TRIGGER_CHANCE)
    # ~35% of 10000 = ~3500
    assert 3000 < triggered < 4000
