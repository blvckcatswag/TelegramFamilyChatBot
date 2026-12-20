from app.db import database
from app.db.repositories._rows import optional_record, records
from app.models.roulette import RouletteRow


async def create_roulette(chat_id: int, participants: str, loser_id: int) -> int:
    db = await database.get_db()
    rid = await db.execute(
        "INSERT INTO Roulette (chat_id, participants, loser_id) VALUES ($1, $2, $3) RETURNING id",
        chat_id, participants, loser_id,
    )
    if rid is None:
        raise RuntimeError("Insert returned no ID")
    return rid


async def get_roulette_survival_count(chat_id: int, user_id: int) -> int:
    db = await database.get_db()
    rows = await db.fetch(
        "SELECT participants, loser_id FROM Roulette WHERE chat_id=$1", chat_id,
    )
    import json
    survived = 0
    for r in rows:
        try:
            participants = json.loads(r["participants"])
        except (json.JSONDecodeError, TypeError):
            continue
        if user_id in participants and r["loser_id"] != user_id:
            survived += 1
    return survived



_ROULETTE_FIELDS = frozenset({
    "msg_id", "phase", "players", "play_order",
    "bullet_pos", "shot_count", "current_idx", "results", "loser_id",
})


async def create_active_roulette(chat_id: int, msg_id: int, players_json: str) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO RouletteActiveGame (chat_id, msg_id, players) VALUES ($1, $2, $3)",
        chat_id, msg_id, players_json,
    )


async def get_active_roulette(chat_id: int) -> RouletteRow | None:
    db = await database.get_db()
    return optional_record(RouletteRow, await db.fetchrow(
        "SELECT * FROM RouletteActiveGame WHERE chat_id=$1", chat_id,
    ))


async def get_all_active_roulettes() -> list[RouletteRow]:
    db = await database.get_db()
    return records(RouletteRow, await db.fetch("SELECT * FROM RouletteActiveGame"))


async def update_active_roulette(chat_id: int, **fields) -> None:
    if not fields:
        return
    bad = set(fields) - _ROULETTE_FIELDS
    if bad:
        raise ValueError(f"Invalid fields: {bad}")
    db = await database.get_db()
    parts = []
    args = []
    for i, (k, v) in enumerate(fields.items(), 1):
        parts.append(f"{k}=${i}")
        args.append(v)
    args.append(chat_id)
    sql = f"UPDATE RouletteActiveGame SET {', '.join(parts)} WHERE chat_id=${len(args)}"
    await db.execute(sql, *args)


async def delete_active_roulette(chat_id: int) -> None:
    db = await database.get_db()
    await db.execute("DELETE FROM RouletteActiveGame WHERE chat_id=$1", chat_id)


async def get_last_roulette_time(chat_id: int, user_id: int) -> str | None:
    db = await database.get_db()
    # Limit scan to recent games only (cooldown is 10 min, so last 20 is plenty)
    rows = await db.fetch(
        "SELECT created_at, participants FROM Roulette "
        "WHERE chat_id=$1 ORDER BY id DESC LIMIT 50",
        chat_id,
    )
    import json
    for r in rows:
        try:
            participants = json.loads(r["participants"])
        except (json.JSONDecodeError, TypeError):
            continue
        if user_id in participants:
            val = r["created_at"]
            return val.isoformat() if hasattr(val, 'isoformat') else str(val)
    return None


async def complete_round(chat_id: int, msg_id: int, participants: str, loser_id: int) -> bool:
    """Consume the exact active game and append history in one transaction."""
    db = await database.get_db()
    async with db.transaction() as conn:
        removed = await conn.fetchval(
            "DELETE FROM RouletteActiveGame WHERE chat_id=$1 AND msg_id=$2 RETURNING chat_id",
            chat_id, msg_id,
        )
        if removed is None:
            return False
        await conn.execute(
            "INSERT INTO Roulette (chat_id, participants, loser_id) VALUES ($1, $2, $3)",
            chat_id, participants, loser_id,
        )
        return True
