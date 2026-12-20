from datetime import date
from time import time

from app.db import database
from app.models.awards import Award, Month


async def scores(chat_id: int, month: Month) -> tuple[list[dict], list[dict]]:
    db = await database.get_db()
    start, end = month.bounds(db.is_postgres)
    rows = await db.fetch(
        """
        SELECT 'duel_master' AS kind, winner_id AS user_id, COUNT(*) AS points
        FROM Duel WHERE chat_id=$1 AND created_at >= $2 AND created_at < $3
          AND winner_id IS NOT NULL GROUP BY winner_id
        UNION ALL
        SELECT 'beloved', to_user_id, COUNT(*) FROM MessageReaction
        WHERE chat_id=$1 AND created_at >= $2 AND created_at < $3
          AND to_user_id IS NOT NULL GROUP BY to_user_id
        UNION ALL
        SELECT 'clown', to_user_id, COUNT(*) FROM MessageReaction
        WHERE chat_id=$1 AND created_at >= $2 AND created_at < $3
          AND to_user_id IS NOT NULL AND emoji='🤡' GROUP BY to_user_id
        UNION ALL
        SELECT 'yasno_master', user_id, COUNT(*) FROM TranslatorLog
        WHERE chat_id=$1 AND created_at >= $2 AND created_at < $3 GROUP BY user_id
        UNION ALL
        SELECT 'clean_master', user_id, COUNT(*) FROM HomeActions
        WHERE chat_id=$1 AND date >= $4 AND date < $5 GROUP BY user_id
        UNION ALL
        SELECT kind, user_id, points FROM GameMonth WHERE chat_id=$1 AND period=$6 AND points>0
        """,
        chat_id, start, end, month.first.isoformat(), month.following.isoformat(),
        month.first.strftime("%Y-%m"),
    )
    games = await db.fetch(
        "SELECT participants, loser_id FROM Roulette WHERE chat_id=$1 AND created_at >= $2 AND created_at < $3",
        chat_id, start, end,
    )
    return rows, games


async def names(chat_id: int) -> dict[int, str]:
    db = await database.get_db()
    rows = await db.fetch('SELECT user_id, first_name, username FROM "User" WHERE chat_id=$1', chat_id)
    return {r["user_id"]: r["first_name"] or r["username"] or "?" for r in rows}


async def save_month(chat_id: int, month: Month, awards: list[Award], *, announce: bool) -> bool:
    db = await database.get_db()
    async with db.transaction() as conn:
        claimed = await conn.fetchval(
            """INSERT INTO AwardPeriod(chat_id, period, pending) VALUES ($1,$2,$3)
               ON CONFLICT DO NOTHING RETURNING period""",
            chat_id, month.first.isoformat(), int(announce and bool(awards)),
        )
        if not claimed:
            return False
        for award in awards:
            await conn.execute(
                """INSERT INTO MonthlyAward(chat_id, year, month, award_type, user_id, value)
                   VALUES ($1,$2,$3,$4,$5,$6) ON CONFLICT DO NOTHING""",
                chat_id, month.year, month.month, award.kind, award.user_id, award.value,
            )
    return True


async def last_closed(chat_id: int) -> date | None:
    db = await database.get_db()
    value = await db.fetchval("SELECT MAX(period) FROM AwardPeriod WHERE chat_id=$1", chat_id)
    return date.fromisoformat(value) if value else None


async def claim_delivery(chat_id: int) -> tuple[Month, int] | None:
    db = await database.get_db()
    now = int(time())
    lease = now + 600
    period = await db.write_returning(
        """UPDATE AwardPeriod SET lease_until=$2
           WHERE chat_id=$1 AND pending=1 AND lease_until <= $3 AND period=(
               SELECT MIN(period) FROM AwardPeriod WHERE chat_id=$1 AND pending=1
           ) RETURNING period""", chat_id, lease, now,
    )
    if not period:
        return None
    day = date.fromisoformat(period)
    return Month(day.year, day.month), lease


async def delivered(chat_id: int, month: Month, lease: int) -> None:
    db = await database.get_db()
    await db.execute(
        "UPDATE AwardPeriod SET pending=0 WHERE chat_id=$1 AND period=$2 AND lease_until=$3",
        chat_id, month.first.isoformat(), lease,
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
