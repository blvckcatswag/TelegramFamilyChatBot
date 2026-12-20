from app.db import database


async def get_cactus(chat_id: int, user_id: int) -> dict:
    db = await database.get_db()
    row = await db.fetchrow(
        "SELECT * FROM GameCactus WHERE chat_id=$1 AND user_id=$2", chat_id, user_id,
    )
    if row:
        return dict(row)
    await db.execute(
        "INSERT INTO GameCactus (chat_id, user_id) VALUES ($1, $2) ON CONFLICT (chat_id, user_id) DO NOTHING",
        chat_id, user_id,
    )
    row = await db.fetchrow("SELECT * FROM GameCactus WHERE chat_id=$1 AND user_id=$2", chat_id, user_id)
    return dict(row)


async def update_cactus(chat_id: int, user_id: int, height_cm: int, today: str,
                        waters_today: int | None = None) -> None:
    db = await database.get_db()
    if waters_today is not None:
        await db.execute(
            "UPDATE GameCactus SET height_cm=$1, last_play_date=$2, total_plays=total_plays+1, waters_today=$3 WHERE chat_id=$4 AND user_id=$5",
            height_cm, today, waters_today, chat_id, user_id,
        )
    else:
        await db.execute(
            "UPDATE GameCactus SET height_cm=$1, last_play_date=$2, total_plays=total_plays+1 WHERE chat_id=$3 AND user_id=$4",
            height_cm, today, chat_id, user_id,
        )


async def reset_cactus(chat_id: int, user_id: int) -> None:
    """Kill the cactus — reset height to 0."""
    db = await database.get_db()
    await db.execute(
        "UPDATE GameCactus SET height_cm=0, waters_today=0 WHERE chat_id=$1 AND user_id=$2",
        chat_id, user_id,
    )


async def get_cactus_top(chat_id: int, limit: int = 10) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        'SELECT gc.*, u.first_name, u.username FROM GameCactus gc '
        'JOIN "User" u ON gc.user_id=u.user_id AND gc.chat_id=u.chat_id '
        'WHERE gc.chat_id=$1 ORDER BY gc.height_cm DESC LIMIT $2',
        chat_id, limit,
    )
