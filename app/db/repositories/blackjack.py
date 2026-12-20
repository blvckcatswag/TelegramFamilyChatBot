from datetime import datetime, timedelta

from app.db import database
from app.utils.helpers import KYIV_TZ, now_kyiv


async def get_blackjack_profile(chat_id: int, user_id: int) -> dict:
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
        return {"chat_id": chat_id, "user_id": user_id, "balance": 5000,
                "total_games": 0, "wins": 0, "losses": 0, "draws": 0,
                "max_balance": 5000, "last_weekly": None}
    return row


async def update_blackjack_balance(chat_id: int, user_id: int, delta: int, outcome: str):
    """outcome: 'win' | 'loss' | 'draw'. Atomic SQL update."""
    db = await database.get_db()
    await get_blackjack_profile(chat_id, user_id)  # ensure row exists
    await db.execute(
        """UPDATE BlackjackProfile
           SET balance = GREATEST(0, balance + $1),
               max_balance = GREATEST(max_balance, GREATEST(0, balance + $1)),
               total_games = total_games + 1,
               wins = wins + $2,
               losses = losses + $3,
               draws = draws + $4
           WHERE chat_id = $5 AND user_id = $6""",
        delta,
        1 if outcome == "win" else 0,
        1 if outcome == "loss" else 0,
        1 if outcome == "draw" else 0,
        chat_id, user_id,
    )
    row = await db.fetchrow(
        "SELECT balance FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2",
        chat_id, user_id,
    )
    return row["balance"]


async def claim_weekly_credits(chat_id: int, user_id: int):
    """Returns True if credits were given, or datetime of next available claim."""
    db = await database.get_db()
    profile = await get_blackjack_profile(chat_id, user_id)
    last = profile.get("last_weekly")
    if last:
        last_dt = datetime.fromisoformat(last)
        if last_dt.tzinfo is None:
            last_dt = last_dt.replace(tzinfo=KYIV_TZ)
        next_dt = last_dt + timedelta(days=7)
        if now_kyiv() < next_dt:
            return next_dt
    await db.execute(
        """UPDATE BlackjackProfile SET balance=balance+5000, last_weekly=$1
           WHERE chat_id=$2 AND user_id=$3""",
        now_kyiv().isoformat(), chat_id, user_id,
    )
    return True


async def get_blackjack_top(chat_id: int, limit: int = 5) -> list[dict]:
    db = await database.get_db()
    return await db.fetch(
        """SELECT bp.user_id, bp.balance, bp.wins, bp.losses, bp.total_games,
                  u.first_name, u.username
           FROM BlackjackProfile bp
           JOIN "User" u ON bp.user_id=u.user_id AND bp.chat_id=u.chat_id
           WHERE bp.chat_id=$1
           ORDER BY bp.balance DESC LIMIT $2""",
        chat_id, limit,
    )


async def get_blackjack_lenders(chat_id: int, exclude_user_id: int, min_balance: int = 1000) -> list[dict]:
    """Return users in chat who have enough credits to lend."""
    db = await database.get_db()
    return await db.fetch(
        """SELECT bp.user_id, bp.balance, u.first_name, u.username
           FROM BlackjackProfile bp
           JOIN "User" u ON bp.user_id=u.user_id AND bp.chat_id=u.chat_id
           WHERE bp.chat_id=$1 AND bp.user_id != $2 AND bp.balance >= $3
           ORDER BY bp.balance DESC LIMIT 8""",
        chat_id, exclude_user_id, min_balance,
    )


async def transfer_blackjack_credits(chat_id: int, from_user_id: int, to_user_id: int, amount: int) -> bool:
    """Transfer credits from lender to borrower. Returns False if lender has insufficient funds."""
    db = await database.get_db()
    lender = await get_blackjack_profile(chat_id, from_user_id)
    if lender["balance"] < amount:
        return False
    await db.execute(
        "UPDATE BlackjackProfile SET balance=balance-$1 WHERE chat_id=$2 AND user_id=$3",
        amount, chat_id, from_user_id,
    )
    await db.execute(
        """INSERT INTO BlackjackProfile(chat_id, user_id, balance)
           VALUES($1, $2, $3)
           ON CONFLICT(chat_id, user_id) DO UPDATE SET balance=BlackjackProfile.balance+$3""",
        chat_id, to_user_id, amount,
    )
    return True
