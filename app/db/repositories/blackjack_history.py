"""Архив выплат. Одна запись на участника, не на руку."""
import json
import time
from dataclasses import dataclass

from app.db import database
from app.models.blackjack_history import Receipt, Round

MAX_ROUNDS = 30
LIFETIME = 30 * 86_400


@dataclass(frozen=True)
class Page:
    id: int
    finished_at: int
    receipt: Receipt
    position: int
    count: int
    newer: int | None
    older: int | None


async def record(conn, chat_id: int, user_id: int, round_data: Round, balance: int, delta: int) -> int:
    """Вызывать в транзакции выплаты под уже взятой блокировкой профиля."""
    receipt: Receipt = {**round_data, "balance": balance, "delta": delta}
    entry_id = await conn.fetchval(
        """INSERT INTO BlackjackHistory(chat_id,user_id,finished_at,payload)
           VALUES ($1,$2,$3,$4) RETURNING id""",
        chat_id, user_id, int(time.time()), json.dumps(receipt, ensure_ascii=False, separators=(",", ":")),
    )
    await conn.execute(
        """DELETE FROM BlackjackHistory WHERE chat_id=$1 AND user_id=$2 AND id < (
            SELECT id FROM BlackjackHistory WHERE chat_id=$1 AND user_id=$2
            ORDER BY id DESC LIMIT 1 OFFSET $3
        )""", chat_id, user_id, MAX_ROUNDS - 1,
    )
    return entry_id


async def read(chat_id: int, user_id: int, entry_id: int = 0) -> Page | None:
    """Один снимок БД для карточки и её соседей. Ноль открывает последнюю раздачу."""
    db = await database.get_db()
    row = await db.fetchrow(
        """WITH pages AS (
            SELECT id, finished_at,
                   row_number() OVER ordered AS position_no,
                   count(*) OVER () AS total,
                   lag(id) OVER ordered AS newer, lead(id) OVER ordered AS older
            FROM BlackjackHistory WHERE chat_id=$1 AND user_id=$2 AND finished_at>$3
            WINDOW ordered AS (ORDER BY id DESC)
        )
        SELECT pages.*, h.payload FROM pages JOIN BlackjackHistory h USING (id)
        WHERE pages.id=$4 OR ($4=0 AND position_no=1)""",
        chat_id, user_id, int(time.time()) - LIFETIME, entry_id,
    )
    if not row:
        return None
    receipt: Receipt = json.loads(row["payload"])
    if receipt["version"] != 1:
        return None
    return Page(row["id"], row["finished_at"], receipt, row["position_no"], row["total"],
                row["newer"], row["older"])


async def recent(chat_id: int, user_id: int) -> list[tuple[int, Receipt]]:
    """Та же личная история, что в /history, одним запросом для Mini App."""
    db = await database.get_db()
    rows = await db.fetch(
        """SELECT id,payload FROM BlackjackHistory
           WHERE chat_id=$1 AND user_id=$2 AND finished_at>$3 ORDER BY id DESC LIMIT $4""",
        chat_id, user_id, int(time.time()) - LIFETIME, MAX_ROUNDS,
    )
    result: list[tuple[int, Receipt]] = []
    for row in rows:
        item: Receipt = json.loads(row["payload"])
        if item["version"] == 1:
            result.append((item.get("round_id", row["id"]), item))
    return result


async def cleanup() -> None:
    db = await database.get_db()
    await db.execute("DELETE FROM BlackjackHistory WHERE finished_at<=$1", int(time.time()) - LIFETIME)


async def merge_chats(conn, old: int, new: int) -> None:
    await conn.execute("UPDATE BlackjackHistory SET chat_id=$1 WHERE chat_id=$2", new, old)
    await conn.execute(
        """DELETE FROM BlackjackHistory WHERE id IN (
            SELECT id FROM (
                SELECT id, row_number() OVER (PARTITION BY user_id ORDER BY id DESC) AS pos
                FROM BlackjackHistory WHERE chat_id=$1
            ) AS ranked WHERE pos > $2
        )""", new, MAX_ROUNDS,
    )
