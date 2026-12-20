import pytest

from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID


@pytest.mark.asyncio
async def test_weather_cities_limit(setup_chat):
    for i in range(cfg.MAX_WEATHER_CITIES_PER_CHAT):
        ok = await repo.add_weather_city(CHAT_ID, f"City{i}")
        assert ok is True

    ok = await repo.add_weather_city(CHAT_ID, "OverLimit")
    assert ok is False


@pytest.mark.asyncio
async def test_weather_city_remove(setup_chat):
    await repo.add_weather_city(CHAT_ID, "Moscow")
    await repo.remove_weather_city(CHAT_ID, "Moscow")

    cities = await repo.get_weather_cities(CHAT_ID)
    assert len(cities) == 0
