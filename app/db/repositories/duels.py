from app.db import database
from app.db.repositories._rows import records
from app.models.games import DuelStats
from app.models.rankings import DuelRank


async def create_duel(chat_id: int, challenger_id: int, opponent_id: int,
                      winner_id: int, mute_minutes: int) -> int:
    db = await database.get_db()
    rid = await db.execute(
        "INSERT INTO Duel (chat_id, challenger_id, opponent_id, winner_id, mute_minutes) VALUES ($1, $2, $3, $4, $5) RETURNING id",
        chat_id, challenger_id, opponent_id, winner_id, mute_minutes,
    )
    if rid is None:
        raise RuntimeError("Insert returned no ID")
    return rid


async def get_last_duel_time(chat_id: int, user_id: int) -> str | None:
    db = await database.get_db()
    row = await db.fetchrow(
        "SELECT created_at FROM Duel WHERE chat_id=$1 AND (challenger_id=$2 OR opponent_id=$2) ORDER BY created_at DESC LIMIT 1",
        chat_id, user_id,
    )
    if not row:
        return None
    val = row["created_at"]
    return val.isoformat() if hasattr(val, 'isoformat') else str(val)


async def get_duel_stats(chat_id: int, user_id: int) -> DuelStats:
    db = await database.get_db()
    total = await db.fetchval(
        "SELECT COUNT(*) FROM Duel WHERE chat_id=$1 AND (challenger_id=$2 OR opponent_id=$2)",
        chat_id, user_id,
    )
    wins = await db.fetchval(
        "SELECT COUNT(*) FROM Duel WHERE chat_id=$1 AND winner_id=$2",
        chat_id, user_id,
    )
    return DuelStats(total=total or 0, wins=wins or 0)


async def get_duel_top(chat_id: int, limit: int = 10) -> list[DuelRank]:
    db = await database.get_db()
    return records(DuelRank, await db.fetch(
        'SELECT d.winner_id, COUNT(*) as wins, u.first_name, u.username '
        'FROM Duel d JOIN "User" u ON d.winner_id=u.user_id AND d.chat_id=u.chat_id '
        'WHERE d.chat_id=$1 AND d.winner_id IS NOT NULL '
        'GROUP BY d.winner_id, u.first_name, u.username ORDER BY wins DESC LIMIT $2',
        chat_id, limit,
    ))
