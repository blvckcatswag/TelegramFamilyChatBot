from app.db import database


async def save_award(chat_id: int, year: int, month: int, award_type: str,
                     user_id: int, value: str) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO MonthlyAward (chat_id, year, month, award_type, user_id, value) VALUES ($1, $2, $3, $4, $5, $6)",
        chat_id, year, month, award_type, user_id, value,
    )


async def get_awards(chat_id: int, year: int, month: int) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        'SELECT ma.*, u.first_name, u.username FROM MonthlyAward ma '
        'LEFT JOIN "User" u ON ma.user_id=u.user_id AND ma.chat_id=u.chat_id '
        'WHERE ma.chat_id=$1 AND ma.year=$2 AND ma.month=$3',
        chat_id, year, month,
    )


async def get_all_awards(chat_id: int) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        'SELECT ma.*, u.first_name, u.username FROM MonthlyAward ma '
        'LEFT JOIN "User" u ON ma.user_id=u.user_id AND ma.chat_id=u.chat_id '
        'WHERE ma.chat_id=$1 ORDER BY ma.year DESC, ma.month DESC',
        chat_id,
    )
