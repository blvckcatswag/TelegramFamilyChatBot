import json

from app.db import database
from app.db.repositories._rows import optional_record, record, records
from app.db.repositories.blackjack import hold, refund_reservation
from app.db.repositories.blackjack_history import merge_chats as merge_history
from app.db.repositories.electricity import merge_chats as merge_electricity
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
        "INSERT INTO Settings (chat_id, locale) VALUES ($1, NULL) ON CONFLICT (chat_id) DO NOTHING",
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
    async with db.transaction() as conn:
        await _migrate_chat(conn, db.is_postgres, old_chat_id, new_chat_id)


async def _migrate_chat(db, postgres, old_chat_id, new_chat_id):
    old_chat = await db.fetchrow(
        "SELECT * FROM Chat WHERE chat_id=$1" + (" FOR UPDATE" if postgres else ""), old_chat_id,
    )
    if not old_chat or old_chat_id == new_chat_id:
        return

    # Insert new Chat row preserving metadata (ignore if already exists)
    await db.execute(
        """INSERT INTO Chat (chat_id, title, owner_user_id, is_active, is_banned)
           VALUES ($1, $2, $3, $4, $5)
           ON CONFLICT (chat_id) DO NOTHING""",
        new_chat_id, old_chat["title"], old_chat["owner_user_id"],
        old_chat["is_active"], old_chat["is_banned"],
    )

    if postgres:
        # assign_owner также блокирует Chat перед изменением ролей.
        await db.fetchval("SELECT chat_id FROM Chat WHERE chat_id=$1 FOR UPDATE", new_chat_id)
        # Тот же порядок блокировок, что при расчёте общего стола и одиночной игры.
        for table in ("BlackjackTable", "BlackjackSolo", "BlackjackProfile"):
            order = "" if table == "BlackjackTable" else " ORDER BY user_id"
            await db.fetch(
                f"SELECT chat_id FROM {table} WHERE chat_id IN ($1,$2){order} FOR UPDATE",
                old_chat_id, new_chat_id,
            )

    # Таймеры одиночных игр остаются привязанными к старому чату.
    for row in await db.fetch("SELECT user_id FROM BlackjackSolo WHERE chat_id=$1", old_chat_id):
        await refund_reservation(db, old_chat_id, row["user_id"])

    await _resolve_tables(db, old_chat_id, new_chat_id)
    await _merge_scores(db, old_chat_id, new_chat_id)
    await merge_history(db, old_chat_id, new_chat_id)
    await _merge_users(db, old_chat_id, new_chat_id)
    await merge_electricity(db, old_chat_id, new_chat_id)

    # Migrate all child tables
    child_tables = [
        "WeatherCity", "Reminder", "Birthday",
        "BlackjackTable",
        "GameCactus", "GameCat", "Duel", "DuelMatch", "Roulette", "RouletteActiveGame",
        "TranslatorLog", "MuteLog", "MessageAuthor",
        "MessageReaction", "MonthlyAward", "AwardPeriod", "Feedback",
    ]
    # Старые базы сохраняют архив цитат с внешним ключом на Chat.
    if await db.fetchval(
        "SELECT to_regclass('quote') IS NOT NULL" if postgres else
        "SELECT 1 FROM sqlite_master WHERE type='table' AND lower(name)='quote'"
    ):
        child_tables.append("Quote")
    for table in child_tables:
        await db.execute(
            f"UPDATE {table} SET chat_id=$1 WHERE chat_id=$2", new_chat_id, old_chat_id
        )

    # Copy Settings values from old to new
    await db.execute(
        "INSERT INTO Settings (chat_id, locale) VALUES ($1, NULL) ON CONFLICT (chat_id) DO NOTHING",
        new_chat_id,
    )
    old_settings = await db.fetchrow("SELECT * FROM Settings WHERE chat_id=$1", old_chat_id)
    if old_settings:
        await db.execute(
            """UPDATE Settings SET
               weather_enabled=$1, weather_time=$2, translator_enabled=$3,
               games_enabled=$4, birthdays_enabled=$5, locale=$7
               WHERE chat_id=$6""",
            old_settings["weather_enabled"], old_settings["weather_time"],
            old_settings["translator_enabled"], old_settings["games_enabled"],
            old_settings["birthdays_enabled"], new_chat_id, old_settings["locale"],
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


async def _merge_users(db, old, new):
    owner = await db.fetchval(
        """SELECT user_id FROM "User" WHERE chat_id IN ($1,$2) AND role='owner'
           ORDER BY CASE WHEN chat_id=$2 THEN 0 ELSE 1 END, user_id LIMIT 1""", old, new,
    )
    await db.execute(
        """DELETE FROM "User" WHERE chat_id=$1 AND user_id IN
           (SELECT user_id FROM "User" WHERE chat_id=$2)""", old, new,
    )
    await db.execute('UPDATE "User" SET chat_id=$1 WHERE chat_id=$2', new, old)
    if owner is not None:
        await db.execute(
            """UPDATE "User" SET role=CASE WHEN user_id=$2 THEN 'owner' ELSE 'user' END
               WHERE chat_id=$1 AND (role='owner' OR user_id=$2)""", new, owner,
        )
        await db.execute("UPDATE Chat SET owner_user_id=$2 WHERE chat_id=$1", new, owner)


async def _resolve_tables(db, old, new):
    tables = {row["chat_id"]: json.loads(row["state"]) for row in await db.fetch(
        "SELECT chat_id,state FROM BlackjackTable WHERE chat_id IN ($1,$2)", old, new,
    )}
    if old in tables and new in tables:
        keep_old = tables[new]["phase"] == "closed" and tables[old]["phase"] != "closed"
        discard = new if keep_old else old
        await _refund_table(db, discard, tables.pop(discard))

    # После вычета второго стартового капитала остаток должен покрывать все резервы.
    uncovered = {row["user_id"] for row in await db.fetch(
        """SELECT a.user_id FROM BlackjackProfile a
           JOIN BlackjackProfile b ON a.user_id=b.user_id
           WHERE a.chat_id=$1 AND b.chat_id=$2 AND a.received_start AND b.received_start
             AND a.balance+b.balance < 5000""", old, new,
    )}
    for chat, table in tables.items():
        if table["phase"] in ("lobby", "play") and any(p["uid"] in uncovered for p in table["players"]):
            await _refund_table(db, chat, table)
    for row in await db.fetch("SELECT user_id FROM BlackjackSolo WHERE chat_id=$1", new):
        if row["user_id"] in uncovered:
            await refund_reservation(db, new, row["user_id"])


async def _refund_table(db, chat, table):
    if table["phase"] in ("lobby", "play"):
        for player in table["players"]:
            if not await hold(db, chat, player["uid"], -player["stake"]):
                raise RuntimeError("Отсутствует профиль участника стола")
    await db.execute("DELETE FROM BlackjackTable WHERE chat_id=$1", chat)


async def _merge_scores(db, old, new):
    # Вычитаем только повторно выданный стартовый капитал.
    combined = """BlackjackProfile.balance + excluded.balance -
                  CASE WHEN BlackjackProfile.received_start AND excluded.received_start THEN 5000 ELSE 0 END"""
    await db.execute(
        f"""INSERT INTO BlackjackProfile
               (chat_id,user_id,balance,total_games,wins,losses,draws,max_balance,last_weekly,received_start)
           SELECT $2,user_id,balance,total_games,wins,losses,draws,max_balance,last_weekly,received_start
           FROM BlackjackProfile WHERE chat_id=$1
           ON CONFLICT(chat_id,user_id) DO UPDATE SET
               balance=GREATEST(0, {combined}),
               max_balance=GREATEST(BlackjackProfile.max_balance, excluded.max_balance, {combined}),
               received_start=BlackjackProfile.received_start OR excluded.received_start,
               total_games=BlackjackProfile.total_games + excluded.total_games,
               wins=BlackjackProfile.wins + excluded.wins,
               losses=BlackjackProfile.losses + excluded.losses,
               draws=BlackjackProfile.draws + excluded.draws,
               last_weekly=CASE WHEN BlackjackProfile.last_weekly IS NULL OR
                                     BlackjackProfile.last_weekly < excluded.last_weekly
                                THEN excluded.last_weekly ELSE BlackjackProfile.last_weekly END""",
        old, new,
    )
    await db.execute("DELETE FROM BlackjackProfile WHERE chat_id=$1", old)
    await db.execute(
        """INSERT INTO GameMonth(chat_id,user_id,period,kind,points)
           SELECT $2,user_id,period,kind,points FROM GameMonth WHERE chat_id=$1
           ON CONFLICT(chat_id,user_id,period,kind) DO UPDATE SET
               points=GameMonth.points + excluded.points""", old, new,
    )
    await db.execute("DELETE FROM GameMonth WHERE chat_id=$1", old)
