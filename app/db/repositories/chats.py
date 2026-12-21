from app.db import database
from app.db.repositories._rows import optional_record, record, records
from app.models.identity import Chat, ChatCount, ChatSummary


async def get_or_create_chat(
    chat_id: int,
    title: str | None = None,
    owner_user_id: int | None = None,
) -> Chat:
    db = await database.get_db()

    await db.execute(
        """
        INSERT INTO Chat (chat_id, title, owner_user_id)
        VALUES ($1, $2, $3)
        ON CONFLICT(chat_id) DO UPDATE SET
            title = COALESCE(EXCLUDED.title, Chat.title),
            is_active = TRUE
        """,
        chat_id, title, owner_user_id,
    )

    await db.execute(
        "INSERT INTO Settings (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING",
        chat_id,
    )
    await db.execute(
        "INSERT INTO HomeOrder (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING",
        chat_id,
    )

    row = await db.fetchrow("SELECT * FROM Chat WHERE chat_id=$1", chat_id)
    return record(Chat, row)


async def set_chat_active(chat_id: int, active: bool) -> None:
    db = await database.get_db()
    await db.execute("UPDATE Chat SET is_active=$1 WHERE chat_id=$2", active, chat_id)


async def set_chat_banned(chat_id: int, banned: bool) -> None:
    db = await database.get_db()
    await db.execute("UPDATE Chat SET is_banned=$1 WHERE chat_id=$2", banned, chat_id)


async def is_chat_banned(chat_id: int) -> bool:
    db = await database.get_db()
    row = await db.fetchrow("SELECT is_banned FROM Chat WHERE chat_id=$1", chat_id)
    return bool(row and row["is_banned"])


async def get_all_active_chats() -> list[Chat]:
    db = await database.get_db()
    return records(Chat, await db.fetch("SELECT * FROM Chat WHERE is_active=$1 AND is_banned=$2", True, False))


async def get_chat_summary(chat_id: int) -> ChatSummary | None:
    db = await database.get_db()
    return optional_record(ChatSummary, await db.fetchrow(
        """SELECT title, is_active, is_banned,
                  (SELECT COUNT(*) FROM "User" WHERE chat_id=$1) AS user_count
           FROM Chat WHERE chat_id=$1""", chat_id,
    ))


async def get_chat_count() -> ChatCount:
    db = await database.get_db()
    total = await db.fetchval("SELECT COUNT(*) FROM Chat")
    active = await db.fetchval("SELECT COUNT(*) FROM Chat WHERE is_active=$1", True)
    return {"total": total, "active": active}


async def migrate_chat(old_chat_id: int, new_chat_id: int) -> None:
    """Update all records from old_chat_id to new_chat_id after Telegram supergroup migration."""
    db = await database.get_db()
    old_chat = await db.fetchrow("SELECT * FROM Chat WHERE chat_id=$1", old_chat_id)
    if not old_chat:
        return

    # Insert new Chat row preserving metadata (ignore if already exists)
    await db.execute(
        """INSERT INTO Chat (chat_id, title, owner_user_id, is_active, is_banned)
           VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (chat_id) DO NOTHING""",
        new_chat_id, old_chat["title"], old_chat["owner_user_id"],
        old_chat["is_active"], old_chat["is_banned"],
    )

    # Migrate all child tables
    child_tables = [
        '"User"', "WeatherCity", "Reminder", "Birthday",
        "ElectricityFamily", "ElectricityLine", "ElectricityCard", "ElectricityMute",
        "ElectricityAlert", "ElectricityPlan",
        "GameCactus", "GameCat", "Duel", "Roulette", "RouletteActiveGame",
        "TranslatorLog", "MuteLog", "MessageAuthor",
        "MessageReaction", "MonthlyAward", "AwardPeriod", "GameMonth", "Feedback",
    ]
    # Старые базы сохраняют архив цитат с внешним ключом на Chat.
    if await db.fetchval(
        "SELECT to_regclass('quote') IS NOT NULL" if db.is_postgres else
        "SELECT 1 FROM sqlite_master WHERE type='table' AND lower(name)='quote'"
    ):
        child_tables.append("Quote")
    for table in child_tables:
        await db.execute(
            f"UPDATE {table} SET chat_id=$1 WHERE chat_id=$2", new_chat_id, old_chat_id
        )

    # Copy Settings values from old to new
    await db.execute(
        "INSERT INTO Settings (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING",
        new_chat_id,
    )
    old_settings = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", old_chat_id)
    if old_settings:
        await db.execute(
            """UPDATE Settings SET
               weather_enabled=$1, weather_time=$2, translator_enabled=$3,
               games_enabled=$4, birthdays_enabled=$5
               WHERE chat_id=$6""",
            old_settings["weather_enabled"], old_settings["weather_time"],
            old_settings["translator_enabled"], old_settings["games_enabled"],
            old_settings["birthdays_enabled"],
            new_chat_id,
        )
        await db.execute("DELETE FROM Settings WHERE chat_id=$1", old_chat_id)

    # Copy HomeOrder score from old to new
    await db.execute(
        "INSERT INTO HomeOrder (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING",
        new_chat_id,
    )
    old_ho = await db.fetchrow("SELECT order_score FROM HomeOrder WHERE chat_id=$1", old_chat_id)
    if old_ho:
        await db.execute(
            "UPDATE HomeOrder SET order_score=$1 WHERE chat_id=$2",
            old_ho["order_score"], new_chat_id,
        )
        await db.execute("DELETE FROM HomeOrder WHERE chat_id=$1", old_chat_id)

    await db.execute("DELETE FROM Chat WHERE chat_id=$1", old_chat_id)
