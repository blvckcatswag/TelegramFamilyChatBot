from app.db import database
from app.db.repositories.activity import add_points
from app.db.repositories._rows import records
from app.models.games import Cactus
from app.models.rankings import CactusRank


async def get_cactus(chat_id: int, user_id: int) -> Cactus:
    db = await database.get_db()
    query = """
    SELECT id, chat_id, user_id, height_cm, last_play_date, total_plays,
           waters_today
    FROM GameCactus WHERE chat_id=$1 AND user_id=$2
    """
    row = await db.fetchrow(query, chat_id, user_id)
    if row is None:
        await db.execute(
            "INSERT INTO GameCactus (chat_id, user_id) VALUES ($1, $2) ON CONFLICT (chat_id, user_id) DO NOTHING",
            chat_id, user_id,
        )
        row = await db.fetchrow(query, chat_id, user_id)
    if row is None:
        raise RuntimeError("Missing cactus after creation")
    return Cactus(**row)


async def update_cactus(chat_id: int, user_id: int, height_cm: int, today: str,
                        waters_today: int | None = None) -> None:
    db = await database.get_db()
    async with db.transaction() as conn:
        query = "SELECT height_cm FROM GameCactus WHERE chat_id=$1 AND user_id=$2"
        previous = await conn.fetchval(query + (" FOR UPDATE" if db.is_postgres else ""), chat_id, user_id)
        if waters_today is not None:
            await conn.execute(
                "UPDATE GameCactus SET height_cm=$1, last_play_date=$2, total_plays=total_plays+1, waters_today=$3 WHERE chat_id=$4 AND user_id=$5",
                height_cm, today, waters_today, chat_id, user_id,
            )
        else:
            await conn.execute(
                "UPDATE GameCactus SET height_cm=$1, last_play_date=$2, total_plays=total_plays+1 WHERE chat_id=$3 AND user_id=$4",
                height_cm, today, chat_id, user_id,
            )
        if previous is not None:
            await add_points(conn, chat_id, user_id, today, "cactus_king", max(0, height_cm - previous))


async def reset_cactus(chat_id: int, user_id: int) -> None:
    """Kill the cactus — reset height to 0."""
    db = await database.get_db()
    await db.execute(
        "UPDATE GameCactus SET height_cm=0, waters_today=0 WHERE chat_id=$1 AND user_id=$2",
        chat_id, user_id,
    )


async def get_cactus_top(chat_id: int, limit: int = 10) -> list[CactusRank]:
    db = await database.get_db()
    return records(CactusRank, await db.fetch(
        'SELECT gc.*, u.first_name, u.username FROM GameCactus gc '
        'JOIN "User" u ON gc.user_id=u.user_id AND gc.chat_id=u.chat_id '
        'WHERE gc.chat_id=$1 ORDER BY gc.height_cm DESC LIMIT $2',
        chat_id, limit,
    ))
