from app.db import database
from app.db.repositories._rows import record
from app.models.identity import Settings

TOGGLES = frozenset({
    "weather_enabled", "translator_enabled", "games_enabled", "birthdays_enabled", "quotes_enabled",
})


async def get_settings(chat_id: int) -> Settings:
    db = await database.get_db()
    row = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", chat_id)
    if row:
        return record(Settings, row)
    await db.execute("INSERT INTO Settings (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING", chat_id)
    row = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", chat_id)
    return record(Settings, row)


async def update_setting(chat_id: int, key: str, value) -> None:
    if key not in TOGGLES and key != "weather_time":
        return
    db = await database.get_db()
    # Dynamic column name is safe — validated against allowlist
    await db.execute(f"UPDATE Settings SET {key}=$1 WHERE chat_id=$2", value, chat_id)
