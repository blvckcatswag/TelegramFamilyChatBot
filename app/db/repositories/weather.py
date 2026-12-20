from app.db import database


async def add_weather_city(chat_id: int, city_name: str) -> bool:
    db = await database.get_db()
    count = await db.fetchval("SELECT COUNT(*) FROM WeatherCity WHERE chat_id=$1", chat_id)
    from app.config.settings import MAX_WEATHER_CITIES_PER_CHAT
    if count >= MAX_WEATHER_CITIES_PER_CHAT:
        return False
    await db.execute(
        "INSERT INTO WeatherCity (chat_id, city_name) VALUES ($1, $2) ON CONFLICT (chat_id, city_name) DO NOTHING",
        chat_id, city_name,
    )
    return True


async def remove_weather_city(chat_id: int, city_name: str) -> None:
    db = await database.get_db()
    await db.execute("DELETE FROM WeatherCity WHERE chat_id=$1 AND city_name=$2", chat_id, city_name)


async def get_weather_cities(chat_id: int) -> list[str]:
    db = await database.get_db()
    rows = await db.fetch("SELECT city_name FROM WeatherCity WHERE chat_id=$1", chat_id)
    return [r["city_name"] for r in rows]
