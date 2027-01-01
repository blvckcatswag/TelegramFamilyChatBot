from datetime import datetime, timedelta
from typing import Literal

from app.db import database
from app.db.repositories import blackjack_history
from app.db.repositories.activity import add_points
from app.db.repositories._rows import record, records
from app.models.blackjack_history import Round
from app.models.games import BlackjackProfile, InsufficientFunds, MissingSoloReservation
from app.models.rankings import BlackjackRank, Lender
from app.utils.helpers import KYIV_TZ, now_kyiv


async def get_blackjack_profile(chat_id: int, user_id: int) -> BlackjackProfile:
    db = await database.get_db()
    query = """SELECT chat_id,user_id,balance,total_games,wins,losses,draws,max_balance,last_weekly
               FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2"""
    row = await db.fetchrow(query, chat_id, user_id)
    if not row:
        await db.execute(
            "INSERT INTO BlackjackProfile(chat_id, user_id) VALUES($1, $2) ON CONFLICT DO NOTHING",
            chat_id, user_id,
        )
        row = await db.fetchrow(query, chat_id, user_id)
    return record(BlackjackProfile, row)


async def update_blackjack_balance(chat_id: int, user_id: int, delta: int, outcome: str):
    """outcome: 'win' | 'loss' | 'draw'. Atomic SQL update."""
    db = await database.get_db()
    await get_blackjack_profile(chat_id, user_id)  # ensure row exists
    async with db.transaction() as conn:
        return await settle(conn, db.is_postgres, chat_id, user_id, delta, outcome, 0)


async def solo_balance(chat_id: int, user_id: int, stake: int) -> int:
    db = await database.get_db()
    balance = await db.fetchval(
        """SELECT p.balance + s.stake FROM BlackjackProfile p
           JOIN BlackjackSolo s USING (chat_id,user_id)
           WHERE p.chat_id=$1 AND p.user_id=$2 AND s.stake=$3""", chat_id, user_id, stake,
    )
    if balance is None:
        raise MissingSoloReservation
    return balance


async def check_solo(conn, postgres, chat_id, user_id, revision):
    current = await conn.fetchval(
        "SELECT stake FROM BlackjackSolo WHERE chat_id=$1 AND user_id=$2" +
        (" FOR UPDATE" if postgres else ""), chat_id, user_id,
    )
    saved = await conn.fetchval(
        "SELECT revision FROM BlackjackSoloState WHERE chat_id=$1 AND user_id=$2", chat_id, user_id,
    )
    if current is None or saved != revision:
        raise MissingSoloReservation


async def settle_solo(chat_id, user_id, stake, doubled, first_move, delta, outcome,
                      history: Round | None = None, previous=None):
    db = await database.get_db()
    async with db.transaction() as conn:
        if not first_move:
            await check_solo(conn, db.is_postgres, chat_id, user_id, previous)
        held = 0 if first_move else await release_solo(conn, chat_id, user_id)
        if not first_move and held != stake:
            raise MissingSoloReservation
        if first_move or doubled:
            if not await hold(conn, chat_id, user_id, stake):
                raise InsufficientFunds
            held += stake
        return await settle(conn, db.is_postgres, chat_id, user_id, delta, outcome, held, history)


async def hold(conn, chat_id, user_id, amount):
    balance = await conn.fetchval(
        """UPDATE BlackjackProfile SET balance=balance-$1, max_balance=GREATEST(max_balance, balance-$1)
           WHERE chat_id=$2 AND user_id=$3 AND balance >= $1 RETURNING balance""",
        amount, chat_id, user_id,
    )
    return balance is not None


async def active_solos():
    db = await database.get_db()
    return await db.fetch("SELECT * FROM BlackjackSoloState")


async def save_solo(chat_id, user_id, previous, snapshot):
    db = await database.get_db()
    async with db.transaction() as conn:
        await check_solo(conn, db.is_postgres, chat_id, user_id, previous)
        await conn.execute(
            """UPDATE BlackjackSoloState
               SET revision=$3, message_id=$4, menu_id=$5, deadline=$6, state=$7
               WHERE chat_id=$1 AND user_id=$2""",
            chat_id, user_id, *snapshot,
        )


async def reserve_solo(chat_id, user_id, stake, snapshot=None):
    db = await database.get_db()
    async with db.transaction() as conn:
        if not await hold(conn, chat_id, user_id, stake):
            return False
        await conn.execute("INSERT INTO BlackjackSolo VALUES ($1,$2,$3)", chat_id, user_id, stake)
        if snapshot:
            await conn.execute(
                """INSERT INTO BlackjackSoloState(chat_id,user_id,revision,message_id,menu_id,deadline,state)
                   VALUES ($1,$2,$3,$4,$5,$6,$7)""",
                chat_id, user_id, *snapshot,
            )
        return True


async def release_solo(conn, chat_id, user_id):
    return await conn.fetchval(
        "DELETE FROM BlackjackSolo WHERE chat_id=$1 AND user_id=$2 RETURNING stake",
        chat_id, user_id,
    ) or 0


async def refund_solo(chat_id=None, user_id=None, previous=None):
    db = await database.get_db()
    async with db.transaction() as conn:
        if previous is not None:
            await check_solo(conn, db.is_postgres, chat_id, user_id, previous)
        keys = [(chat_id, user_id)]
        if chat_id is None:
            rows = await conn.fetch(
                """SELECT s.chat_id,s.user_id FROM BlackjackSolo s
                   LEFT JOIN BlackjackSplit p USING (chat_id,user_id)
                   LEFT JOIN BlackjackSoloState a USING (chat_id,user_id)
                   WHERE p.revision IS NULL AND a.revision IS NULL ORDER BY s.chat_id,s.user_id"""
            )
            keys = [(row["chat_id"], row["user_id"]) for row in rows]
        total = 0
        for chat, player in keys:
            total += await refund_reservation(conn, chat, player)
        return total


async def refund_reservation(conn, chat, player):
    amount = await release_solo(conn, chat, player)
    if amount:
        await hold(conn, chat, player, -amount)
    return amount


async def active_splits():
    db = await database.get_db()
    return await db.fetch("SELECT * FROM BlackjackSplit")


async def save_split(chat_id, user_id, previous, held, revision, *, message_id, deadline, state,
                     outcomes=(), delta=0, history: Round | None = None, solo_revision=None):
    """Проверяем предыдущий ход и резервируем прирост до расчёта обеих рук."""
    db = await database.get_db()
    async with db.transaction() as conn:
        current = await conn.fetchval(
            "SELECT stake FROM BlackjackSolo WHERE chat_id=$1 AND user_id=$2" +
            (" FOR UPDATE" if db.is_postgres else ""), chat_id, user_id,
        )
        if current is None:
            raise MissingSoloReservation
        saved = await conn.fetchval(
            "SELECT revision FROM BlackjackSplit WHERE chat_id=$1 AND user_id=$2", chat_id, user_id,
        )
        if saved != previous:
            raise MissingSoloReservation
        if previous is None:
            removed = await conn.fetchval(
                "DELETE FROM BlackjackSoloState WHERE chat_id=$1 AND user_id=$2 RETURNING revision",
                chat_id, user_id,
            )
            if removed != solo_revision:
                raise MissingSoloReservation
        if held > current and not await hold(conn, chat_id, user_id, held - current):
            raise InsufficientFunds
        if outcomes:
            await release_solo(conn, chat_id, user_id)
            return await settle(conn, db.is_postgres, chat_id, user_id, delta, outcomes, held, history)
        await conn.execute(
            "UPDATE BlackjackSolo SET stake=$1 WHERE chat_id=$2 AND user_id=$3", held, chat_id, user_id,
        )
        await conn.execute(
            """INSERT INTO BlackjackSplit(chat_id,user_id,revision,message_id,deadline,state)
               VALUES ($1,$2,$3,$4,$5,$6)
               ON CONFLICT(chat_id,user_id) DO UPDATE SET revision=excluded.revision,
               message_id=excluded.message_id,deadline=excluded.deadline,state=excluded.state""",
            chat_id, user_id, revision, message_id, deadline, state,
        )


async def settle(conn, postgres, chat_id, user_id, delta, outcome, held, history: Round | None = None):
    outcomes = (outcome,) if isinstance(outcome, str) else outcome
    query = "SELECT balance FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2"
    before = await conn.fetchval(query + (" FOR UPDATE" if postgres else ""), chat_id, user_id)
    balance = await conn.fetchval(
        """UPDATE BlackjackProfile
           SET balance = GREATEST(0, balance + $1),
               max_balance = GREATEST(max_balance, GREATEST(0, balance + $1)),
               total_games = total_games + $7,
               wins = wins + $2,
               losses = losses + $3,
               draws = draws + $4
           WHERE chat_id = $5 AND user_id = $6 RETURNING balance""",
        delta + held,
        outcomes.count("win"), outcomes.count("loss"), outcomes.count("draw"),
        chat_id, user_id, len(outcomes),
    )
    day = now_kyiv().date().isoformat()
    await add_points(conn, chat_id, user_id, day, "blackjack_profit", balance - before - held)
    if history is not None:
        await blackjack_history.record(conn, chat_id, user_id, history, balance, delta)
    if "win" in outcomes:
        await add_points(conn, chat_id, user_id, day, "blackjack_wins", outcomes.count("win"))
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
            """INSERT INTO BlackjackProfile(chat_id, user_id, balance, max_balance, received_start)
               VALUES($1, $2, $3, GREATEST(CAST(5000 AS BIGINT), $3), FALSE)
               ON CONFLICT(chat_id, user_id) DO UPDATE
               SET balance=BlackjackProfile.balance+$3,
                   max_balance=GREATEST(BlackjackProfile.max_balance, BlackjackProfile.balance+$3)""",
            chat_id, to_user_id, amount,
        )
        return True
