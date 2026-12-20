from app.db import database
from app.db.repositories.activity import add_points
from app.db.repositories._rows import records
from app.models.games import Cat
from app.models.rankings import CatRank


async def get_cat(chat_id: int, user_id: int) -> Cat:
    db = await database.get_db()
    query = """
    SELECT id, chat_id, user_id, mood_score, last_play_date, total_plays,
           affinity, last_feed_date, last_pet_date, last_played_date, actions_today
    FROM GameCat WHERE chat_id=$1 AND user_id=$2
    """
    row = await db.fetchrow(query, chat_id, user_id)
    if row is None:
        await db.execute(
            "INSERT INTO GameCat (chat_id, user_id) VALUES ($1, $2) ON CONFLICT (chat_id, user_id) DO NOTHING",
            chat_id, user_id,
        )
        row = await db.fetchrow(query, chat_id, user_id)
    if row is None:
        raise RuntimeError("Missing cat after creation")
    return Cat(**row)


async def update_cat(chat_id: int, user_id: int, mood_score: int, today: str,
                     affinity: int | None = None, action_field: str | None = None,
                     actions_today: int | None = None) -> None:
    db = await database.get_db()
    parts = ["mood_score=$1", "last_play_date=$2", "total_plays=total_plays+1"]
    args = [mood_score, today]
    idx = 3

    if affinity is not None:
        parts.append(f"affinity=${idx}")
        args.append(max(0, min(100, affinity)))
        idx += 1
    if action_field and action_field in ("last_feed_date", "last_pet_date", "last_played_date"):
        parts.append(f"{action_field}=${idx}")
        args.append(today)
        idx += 1
    if actions_today is not None:
        parts.append(f"actions_today=${idx}")
        args.append(actions_today)
        idx += 1

    parts_str = ", ".join(parts)
    args.extend([chat_id, user_id])
    async with db.transaction() as conn:
        query = "SELECT mood_score FROM GameCat WHERE chat_id=$1 AND user_id=$2"
        previous = await conn.fetchval(query + (" FOR UPDATE" if db.is_postgres else ""), chat_id, user_id)
        await conn.execute(
            f"UPDATE GameCat SET {parts_str} WHERE chat_id=${idx} AND user_id=${idx + 1}",
            *args,
        )
        if previous is not None:
            await add_points(conn, chat_id, user_id, today, "cat_lover", max(0, mood_score - previous))


async def decay_cat_affinity() -> int:
    """Daily job: decrease affinity for cats with 0 actions today. Returns count."""
    db = await database.get_db()
    # Decrease affinity by 1 for all cats that had 0 actions today
    if db.is_postgres:
        result = await db.fetchval(
            "WITH updated AS ("
            "  UPDATE GameCat SET affinity = GREATEST(0, affinity - 1), actions_today = 0"
            "  WHERE actions_today = 0 AND affinity > 0 RETURNING 1"
            ") SELECT COUNT(*) FROM updated"
        )
    else:
        result = await db.fetchval(
            "SELECT COUNT(*) FROM GameCat WHERE actions_today = 0 AND affinity > 0"
        )
        await db.execute(
            "UPDATE GameCat SET affinity = MAX(0, affinity - 1), actions_today = 0"
            " WHERE actions_today = 0 AND affinity > 0"
        )
    # Reset actions_today for everyone else too
    await db.execute("UPDATE GameCat SET actions_today = 0 WHERE actions_today > 0")
    return result or 0


async def get_cat_top(chat_id: int, limit: int = 10) -> list[CatRank]:
    db = await database.get_db()
    return records(CatRank, await db.fetch(
        'SELECT gc.*, u.first_name, u.username FROM GameCat gc '
        'JOIN "User" u ON gc.user_id=u.user_id AND gc.chat_id=u.chat_id '
        'WHERE gc.chat_id=$1 ORDER BY gc.mood_score DESC LIMIT $2',
        chat_id, limit,
    ))
