"""Состояние вызова и атомарная запись итога матча."""
from dataclasses import dataclass
from time import time

from app.db import database


@dataclass
class Match:
    match_key: str
    chat_id: int
    message_id: int
    challenger: int
    opponent: int | None
    challenger_name: str
    opponent_name: str
    minutes: int
    deadline: float | None
    phase: str = "waiting"
    version: int = 1
    first_winner: int | None = None
    winner: int | None = None
    multiplier: int = 1
    penalty: str | None = None
    amount: int = 0

    def other(self, user: int) -> int:
        assert self.opponent is not None
        return self.opponent if user == self.challenger else self.challenger


async def active() -> list[dict]:
    db = await database.get_db()
    return await db.fetch("SELECT match_key, deadline FROM DuelMatch WHERE deadline IS NOT NULL")


async def busy(chat: int, user: int) -> bool:
    db = await database.get_db()
    return bool(await db.fetchval(
        """SELECT 1 FROM DuelMatch WHERE chat_id=$1 AND deadline IS NOT NULL
           AND (challenger=$2 OR (opponent=$2 AND phase <> 'waiting'))""", chat, user,
    ))


async def create(m: Match) -> None:
    db = await database.get_db()
    await db.execute("DELETE FROM DuelMatch WHERE closed_at < $1", time() - 86400)
    await db.execute(
        """INSERT INTO DuelMatch (match_key, chat_id, message_id, challenger, opponent,
           challenger_name, opponent_name, minutes, deadline, phase, version)
           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)""",
        m.match_key, m.chat_id, m.message_id, m.challenger, m.opponent,
        m.challenger_name, m.opponent_name, m.minutes, m.deadline, m.phase, m.version,
    )


async def read(key: str) -> Match | None:
    db = await database.get_db()
    row = await db.fetchrow("SELECT * FROM DuelMatch WHERE match_key=$1", key)
    if not row:
        return None
    row.pop("closed_at")
    return Match(**row)


async def save(m: Match) -> bool:
    db = await database.get_db()
    async with db.transaction() as tx:
        updated = await tx.fetchval(
            """UPDATE DuelMatch SET phase=$1, version=version+1, deadline=$2,
               opponent=$3, opponent_name=$4, first_winner=$5, winner=$6, multiplier=$7,
               penalty=$8, closed_at=$11 WHERE match_key=$9 AND version=$10 AND deadline IS NOT NULL
               RETURNING version""",
            m.phase, m.deadline, m.opponent, m.opponent_name, m.first_winner, m.winner,
            m.multiplier, m.penalty, m.match_key, m.version, time() if m.deadline is None else None,
        )
        if updated is None:
            return False
        if m.phase == "finished":
            await tx.execute(
                """INSERT INTO Duel (chat_id, challenger_id, opponent_id, winner_id, mute_minutes)
                   VALUES ($1,$2,$3,$4,$5)""",
                m.chat_id, m.challenger, m.opponent, m.winner, m.minutes * m.multiplier,
            )
            if m.penalty == "fine":
                assert m.winner is not None
                loser = m.other(m.winner)
                lock = " FOR UPDATE" if db.is_postgres else ""
                balance = await tx.fetchval(
                    "SELECT balance FROM BlackjackProfile WHERE chat_id=$1 AND user_id=$2" + lock,
                    m.chat_id, loser,
                )
                if balance and balance > 0:
                    m.amount = min(balance, max(100, balance // 10) * m.multiplier)
                    await tx.execute(
                        "UPDATE BlackjackProfile SET balance=balance-$3 WHERE chat_id=$1 AND user_id=$2",
                        m.chat_id, loser, m.amount,
                    )
                    await tx.execute("UPDATE DuelMatch SET amount=$2 WHERE match_key=$1", m.match_key, m.amount)
    m.version = updated
    return True


async def record_mute(m: Match) -> None:
    db = await database.get_db()
    await db.execute(
        """UPDATE DuelMatch SET penalty='mute', amount=$2, version=$3
           WHERE match_key=$1 AND phase='finished' AND penalty='none'""",
        m.match_key, m.amount, m.version,
    )
