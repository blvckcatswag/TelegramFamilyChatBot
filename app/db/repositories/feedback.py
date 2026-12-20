from app.db import database


async def create_feedback(user_id: int, chat_id: int, username: str | None,
                          category: str, text: str | None) -> int:
    db = await database.get_db()
    rid = await db.execute(
        "INSERT INTO Feedback (user_id, chat_id, username, category, text) "
        "VALUES ($1, $2, $3, $4, $5) RETURNING id",
        user_id, chat_id, username, category, text,
    )
    if rid is None:
        raise RuntimeError("Insert returned no ID")
    return rid


async def get_open_feedback(limit: int = 5, offset: int = 0) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        "SELECT * FROM Feedback WHERE status='open' ORDER BY created_at ASC LIMIT $1 OFFSET $2",
        limit, offset,
    )


async def count_open_feedback() -> int:
    db = await database.get_db()
    return await db.fetchval("SELECT COUNT(*) FROM Feedback WHERE status='open'") or 0


async def close_feedback(feedback_id: int) -> None:
    db = await database.get_db()
    await db.execute("UPDATE Feedback SET status='done' WHERE id=$1", feedback_id)


async def get_feedback_by_id(feedback_id: int) -> dict | None:
    db = await database.get_db()
    return await db.fetchrow("SELECT * FROM Feedback WHERE id=$1", feedback_id)


async def get_all_feedback(
    status: str | None = None,
    category: str | None = None,
) -> list[dict]:
    """Fetch feedback with optional filters. No filter = all records."""
    db = await database.get_db()
    conditions = []
    args = []
    idx = 1

    if status:
        conditions.append(f"status=${idx}")
        args.append(status)
        idx += 1
    if category:
        conditions.append(f"category=${idx}")
        args.append(category)
        idx += 1

    where = f" WHERE {' AND '.join(conditions)}" if conditions else ""
    return await db.fetch(
        f"SELECT * FROM Feedback{where} ORDER BY created_at DESC",
        *args,
    )
