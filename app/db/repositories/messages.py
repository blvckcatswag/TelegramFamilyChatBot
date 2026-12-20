from app.db import database


async def save_message_author(chat_id: int, message_id: int, user_id: int,
                              text: str | None = None, media_type: str | None = None) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO MessageAuthor (chat_id, message_id, user_id, text, media_type) "
        "VALUES ($1, $2, $3, $4, $5) ON CONFLICT (chat_id, message_id) DO NOTHING",
        chat_id, message_id, user_id, text, media_type,
    )


async def get_message_author(chat_id: int, message_id: int) -> int | None:
    db = await database.get_db()
    return await db.fetchval(
        "SELECT user_id FROM MessageAuthor WHERE chat_id=$1 AND message_id=$2",
        chat_id, message_id,
    )


async def cleanup_old_message_authors() -> int:
    """Delete MessageAuthor records older than 30 days. Returns deleted count."""
    db = await database.get_db()
    if db.is_postgres:
        result = await db.fetchval(
            "WITH deleted AS (DELETE FROM MessageAuthor WHERE created_at < NOW() - INTERVAL '30 days' RETURNING 1) SELECT COUNT(*) FROM deleted"
        )
    else:
        count = await db.fetchval(
            "SELECT COUNT(*) FROM MessageAuthor WHERE created_at < datetime('now', '-30 days')"
        )
        await db.execute(
            "DELETE FROM MessageAuthor WHERE created_at < datetime('now', '-30 days')"
        )
        result = count
    return result or 0
