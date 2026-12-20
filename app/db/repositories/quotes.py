from app.db import database
from app.db.repositories._rows import optional_record, records
from app.models.content import AuthorCount, CategoryCount, MessageData, Quote


async def save_quote(chat_id: int, author_id: int, saved_by_id: int,
                     text: str | None, message_id: int | None = None,
                     category: str = "⭐", media_type: str | None = None) -> int | None:
    db = await database.get_db()
    from app.config.settings import MAX_QUOTES_PER_CHAT
    count = await db.fetchval("SELECT COUNT(*) FROM Quote WHERE chat_id=$1", chat_id)
    if count >= MAX_QUOTES_PER_CHAT:
        return None
    try:
        rid = await db.execute(
            "INSERT INTO Quote (chat_id, author_id, saved_by_id, text, message_id, category, media_type) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7) RETURNING id",
            chat_id, author_id, saved_by_id, text, message_id, category, media_type,
        )
        return rid
    except Exception:
        return None


async def get_random_quote(chat_id: int, category: str | None = None) -> Quote | None:
    db = await database.get_db()
    if category:
        return optional_record(Quote, await db.fetchrow(
            'SELECT q.*, u.first_name, u.username FROM Quote q '
            'LEFT JOIN "User" u ON q.author_id=u.user_id AND q.chat_id=u.chat_id '
            'WHERE q.chat_id=$1 AND q.category=$2 ORDER BY RANDOM() LIMIT 1',
            chat_id, category,
        ))
    return optional_record(Quote, await db.fetchrow(
        'SELECT q.*, u.first_name, u.username FROM Quote q '
        'LEFT JOIN "User" u ON q.author_id=u.user_id AND q.chat_id=u.chat_id '
        'WHERE q.chat_id=$1 ORDER BY RANDOM() LIMIT 1',
        chat_id,
    ))


async def get_last_quotes(chat_id: int, limit: int = 5) -> list[Quote]:
    db = await database.get_db()
    return records(Quote, await db.fetch(
        'SELECT q.*, u.first_name, u.username FROM Quote q '
        'LEFT JOIN "User" u ON q.author_id=u.user_id AND q.chat_id=u.chat_id '
        'WHERE q.chat_id=$1 ORDER BY q.created_at DESC LIMIT $2',
        chat_id, limit,
    ))


async def get_message_data(chat_id: int, message_id: int) -> MessageData | None:
    """Get stored message text and author from MessageAuthor."""
    db = await database.get_db()
    return optional_record(MessageData, await db.fetchrow(
        "SELECT user_id, text, media_type FROM MessageAuthor WHERE chat_id=$1 AND message_id=$2",
        chat_id, message_id,
    ))


async def get_quote_count_by_category(chat_id: int) -> list[CategoryCount]:
    db = await database.get_db()
    return records(CategoryCount, await db.fetch(
        "SELECT category, COUNT(*) as cnt FROM Quote WHERE chat_id=$1 GROUP BY category ORDER BY cnt DESC",
        chat_id,
    ))


async def get_quote_counts(chat_id: int) -> list[AuthorCount]:
    db = await database.get_db()
    return records(AuthorCount, await db.fetch(
        'SELECT q.author_id, COUNT(*) as cnt, u.first_name, u.username '
        'FROM Quote q JOIN "User" u ON q.author_id=u.user_id AND q.chat_id=u.chat_id '
        'WHERE q.chat_id=$1 GROUP BY q.author_id, u.first_name, u.username ORDER BY cnt DESC',
        chat_id,
    ))
