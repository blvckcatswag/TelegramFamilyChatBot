from app.db import database


async def get_settings(chat_id: int) -> dict:
    db = await database.get_db()
    row = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", chat_id)
    if row:
        return dict(row)
    await db.execute("INSERT INTO Settings (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING", chat_id)
    row = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", chat_id)
    return dict(row)


async def update_setting(chat_id: int, key: str, value) -> None:
    db = await database.get_db()
    allowed = {"weather_enabled", "weather_time", "translator_enabled", "games_enabled",
               "birthdays_enabled", "quotes_enabled"}
    if key not in allowed:
        return
    # Dynamic column name is safe — validated against allowlist
    await db.execute(f"UPDATE Settings SET {key}=$1 WHERE chat_id=$2", value, chat_id)
