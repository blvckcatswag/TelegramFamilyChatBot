from datetime import datetime, timedelta
from typing import Literal

from app.db import database
from app.db.repositories.activity import add_points
from app.db.repositories._rows import record, records
from app.models.games import BlackjackProfile
from app.models.rankings import BlackjackRank, Lender
from app.utils.helpers import KYIV_TZ, now_kyiv


async def get_blackjack_profile(chat_id: int, user_id: int) -> BlackjackProfile:
    db = await database.get_db()
    row = await db.fetchrow(
        "SELECT * FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2",
        chat_id, user_id,
    )
    if not row:
        await db.execute(
            "INSERT INTO BlackjackProfile(chat_id, user_id) VALUES($1, $2) ON CONFLICT DO NOTHING",
            chat_id, user_id,
        )
        row = await db.fetchrow(
            "SELECT * FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2", chat_id, user_id
        )
    return record(BlackjackProfile, row)


async def update_blackjack_balance(chat_id: int, user_id: int, delta: int, outcome: str):
    """outcome: 'win' | 'loss' | 'draw'. Atomic SQL update."""
    db = await database.get_db()
    await get_blackjack_profile(chat_id, user_id)  # ensure row exists
    async with db.transaction() as conn:
        query = "SELECT balance FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2"
        before = await conn.fetchval(query + (" FOR UPDATE" if db.is_postgres else ""), chat_id, user_id)
        balance = await conn.fetchval(
            """UPDATE BlackjackProfile
               SET balance = GREATEST(0, balance + $1),
                   max_balance = GREATEST(max_balance, GREATEST(0, balance + $1)),
                   total_games = total_games + 1,
                   wins = wins + $2,
                   losses = losses + $3,
                   draws = draws + $4
               WHERE chat_id = $5 AND user_id = $6 RETURNING balance""",
            delta,
            1 if outcome == "win" else 0,
            1 if outcome == "loss" else 0,
            1 if outcome == "draw" else 0,
            chat_id, user_id,
        )
        day = now_kyiv().date().isoformat()
        await add_points(conn, chat_id, user_id, day, "blackjack_profit", balance - before)
        if outcome == "win":
            await add_points(conn, chat_id, user_id, day, "blackjack_wins", 1)
        return balance


async def claim_weekly_credits(chat_id: int, user_id: int) -> Literal[True] | datetime:
    """Serialize claims on the profile row (SQLite uses BEGIN IMMEDIATE)."""
    db = await database.get_db()
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO BlackjackProfile(chat_id, user_id) VALUES($1, $2) ON CONFLICT DO NOTHING",
            chat_id, user_id,
        )
        query = "SELECT last_weekly FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2"
        if db.is_postgres:
            query += " FOR UPDATE"
        last = await conn.fetchval(query, chat_id, user_id)
        now = now_kyiv()
        if last:
            last_dt = datetime.fromisoformat(last)
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=KYIV_TZ)
            next_dt = last_dt + timedelta(days=7)
            if now < next_dt:
                return next_dt
        await conn.execute(
            """UPDATE BlackjackProfile SET balance=balance+5000, last_weekly=$1,
                      max_balance=GREATEST(max_balance, balance+5000)
               WHERE chat_id=$2 AND user_id=$3""",
            now.isoformat(), chat_id, user_id,
        )
        return True


async def get_blackjack_top(chat_id: int, limit: int = 5) -> list[BlackjackRank]:
    db = await database.get_db()
    return records(BlackjackRank, await db.fetch(
        """SELECT bp.user_id, bp.balance, bp.wins, bp.losses, bp.total_games,
                  u.first_name, u.username
           FROM BlackjackProfile bp
           JOIN "User" u ON bp.user_id=u.user_id AND bp.chat_id=u.chat_id
           WHERE bp.chat_id=$1
           ORDER BY bp.balance DESC LIMIT $2""",
        chat_id, limit,
    ))


async def get_blackjack_lenders(chat_id: int, exclude_user_id: int, min_balance: int = 1000) -> list[Lender]:
    """Return users in chat who have enough credits to lend."""
    db = await database.get_db()
    return records(Lender, await db.fetch(
        """SELECT bp.user_id, bp.balance, u.first_name, u.username
           FROM BlackjackProfile bp
           JOIN "User" u ON bp.user_id=u.user_id AND bp.chat_id=u.chat_id
           WHERE bp.chat_id=$1 AND bp.user_id != $2 AND bp.balance >= $3
           ORDER BY bp.balance DESC LIMIT 8""",
        chat_id, exclude_user_id, min_balance,
    ))


async def transfer_blackjack_credits(chat_id: int, from_user_id: int, to_user_id: int, amount: int) -> bool:
    """Commit the debit and credit together, including the insufficient funds check."""
    if from_user_id == to_user_id or amount <= 0:
        return False
    db = await database.get_db()
    async with db.transaction() as conn:
        if db.is_postgres:
            # Lock both profiles in stable order for simultaneous opposite transfers.
            await conn.fetch(
                """SELECT user_id FROM BlackjackProfile
                   WHERE chat_id=$1 AND user_id IN ($2,$3) ORDER BY user_id FOR UPDATE""",
                chat_id, from_user_id, to_user_id,
            )
        debited = await conn.fetchval(
            """UPDATE BlackjackProfile SET balance=balance-$1
               WHERE chat_id=$2 AND user_id=$3 AND balance >= $1 RETURNING user_id""",
            amount, chat_id, from_user_id,
        )
        if debited is None:
            return False
        await conn.execute(
            """INSERT INTO BlackjackProfile(chat_id, user_id, balance, max_balance)
               VALUES($1, $2, $3, GREATEST(5000, $3))
               ON CONFLICT(chat_id, user_id) DO UPDATE
               SET balance=BlackjackProfile.balance+$3,
                   max_balance=GREATEST(BlackjackProfile.max_balance, BlackjackProfile.balance+$3)""",
            chat_id, to_user_id, amount,
        )
        return True
