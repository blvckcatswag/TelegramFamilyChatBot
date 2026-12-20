from app.db import database


async def save_reaction(chat_id: int, message_id: int, from_user_id: int,
                        emoji: str, to_user_id: int | None = None) -> None:
    db = await database.get_db()
    await db.execute(
        "DELETE FROM MessageReaction WHERE chat_id=$1 AND message_id=$2 AND from_user_id=$3",
        chat_id, message_id, from_user_id,
    )
    await db.execute(
        "INSERT INTO MessageReaction (chat_id, message_id, from_user_id, to_user_id, emoji) VALUES ($1, $2, $3, $4, $5)",
        chat_id, message_id, from_user_id, to_user_id, emoji,
    )


async def _month_start_condition(db) -> str:
    """Return SQL for 'start of current month' depending on DB engine."""
    if db.is_postgres:
        return "date_trunc('month', NOW())"
    return "date('now', 'start of month')"


async def get_top_reactions(chat_id: int, limit: int = 5) -> list[dict]:
    db = await database.get_db()
    month_start = await _month_start_condition(db)
    return await db.fetch(
        f"SELECT emoji, COUNT(*) as cnt FROM MessageReaction "
        f"WHERE chat_id=$1 AND created_at >= {month_start} "
        f"GROUP BY emoji ORDER BY cnt DESC LIMIT $2",
        chat_id, limit,
    )


async def get_my_reactions_count(chat_id: int, user_id: int) -> int:
    db = await database.get_db()
    val = await db.fetchval(
        "SELECT COUNT(*) FROM MessageReaction WHERE chat_id=$1 AND to_user_id=$2",
        chat_id, user_id,
    )
    return val or 0


async def get_reactions_received_top(chat_id: int) -> list[dict]:
    db = await database.get_db()
    month_start = await _month_start_condition(db)
    return await db.fetch(
        f'SELECT to_user_id, COUNT(*) as cnt, u.first_name, u.username '
        f'FROM MessageReaction mr JOIN "User" u ON mr.to_user_id=u.user_id AND mr.chat_id=u.chat_id '
        f'WHERE mr.chat_id=$1 AND mr.created_at >= {month_start} AND mr.to_user_id IS NOT NULL '
        f'GROUP BY mr.to_user_id, u.first_name, u.username ORDER BY cnt DESC',
        chat_id,
    )


async def get_clown_reactions_top(chat_id: int) -> list[dict]:
    db = await database.get_db()
    month_start = await _month_start_condition(db)
    return await db.fetch(
        f'SELECT to_user_id, COUNT(*) as cnt, u.first_name, u.username '
        f'FROM MessageReaction mr JOIN "User" u ON mr.to_user_id=u.user_id AND mr.chat_id=u.chat_id '
        f'WHERE mr.chat_id=$1 AND mr.emoji=$2 AND mr.created_at >= {month_start} AND mr.to_user_id IS NOT NULL '
        f'GROUP BY mr.to_user_id, u.first_name, u.username ORDER BY cnt DESC',
        chat_id, "🤡",
    )
