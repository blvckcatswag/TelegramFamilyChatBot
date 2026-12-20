from app.db import database


async def log_translator(chat_id: int, user_id: int, trigger_word: str) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO TranslatorLog (chat_id, user_id, trigger_word) VALUES ($1, $2, $3)",
        chat_id, user_id, trigger_word,
    )


async def get_translator_top(chat_id: int) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        'SELECT t.user_id, COUNT(*) as cnt, u.first_name, u.username '
        'FROM TranslatorLog t JOIN "User" u ON t.user_id=u.user_id AND t.chat_id=u.chat_id '
        'WHERE t.chat_id=$1 GROUP BY t.user_id, u.first_name, u.username ORDER BY cnt DESC',
        chat_id,
    )
