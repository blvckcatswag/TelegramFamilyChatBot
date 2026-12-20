from contextlib import asynccontextmanager

from app.config.settings import HOME_ORDER_MAX, HOME_ORDER_MIN

from app.db import database
from app.models.games import HomeResult


async def get_home_order(chat_id: int) -> int:
    db = await database.get_db()
    val = await db.fetchval("SELECT order_score FROM HomeOrder WHERE chat_id=$1", chat_id)
    if val is not None:
        return val
    await db.execute("INSERT INTO HomeOrder (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING", chat_id)
    return 50


@asynccontextmanager
async def _locked_order(chat_id: int):
    db = await database.get_db()
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO HomeOrder (chat_id) VALUES ($1) ON CONFLICT (chat_id) DO NOTHING", chat_id,
        )
        query = "SELECT order_score FROM HomeOrder WHERE chat_id=$1"
        if db.is_postgres:
            query += " FOR UPDATE"
        yield conn, await conn.fetchval(query, chat_id)


async def _set_order(conn, chat_id: int, score: int) -> int:
    score = max(HOME_ORDER_MIN, min(HOME_ORDER_MAX, score))
    await conn.execute("UPDATE HomeOrder SET order_score=$1 WHERE chat_id=$2", score, chat_id)
    return score


async def update_home_order(chat_id: int, delta: int) -> int:
    async with _locked_order(chat_id) as (conn, current):
        return await _set_order(conn, chat_id, current + delta)


async def complete_action(chat_id: int, user_id: int, action: str, today: str,
                          points: int) -> HomeResult:
    """Return order, completed actions and actual gain in one transaction."""
    async with _locked_order(chat_id) as (conn, current):
        rows = await conn.fetch(
            "SELECT action FROM HomeActions WHERE chat_id=$1 AND user_id=$2 AND date=$3",
            chat_id, user_id, today,
        )
        done = {row["action"] for row in rows}
        if current >= HOME_ORDER_MAX or action in done:
            return HomeResult(current, done, 0)
        await conn.execute(
            "INSERT INTO HomeActions (chat_id, user_id, action, date) VALUES ($1,$2,$3,$4)",
            chat_id, user_id, action, today,
        )
        new = await _set_order(conn, chat_id, current + points)
        return HomeResult(new, done | {action}, new - current)


async def get_home_actions_today(chat_id: int, user_id: int, date: str) -> set[str]:
    db = await database.get_db()
    rows = await db.fetch(
        "SELECT action FROM HomeActions WHERE chat_id=$1 AND user_id=$2 AND date=$3",
        chat_id, user_id, date,
    )
    return {r["action"] for r in rows}


async def add_home_action(chat_id: int, user_id: int, action: str, date: str) -> None:
    db = await database.get_db()
    await db.execute(
        "INSERT INTO HomeActions (chat_id, user_id, action, date) VALUES ($1, $2, $3, $4) ON CONFLICT DO NOTHING",
        chat_id, user_id, action, date,
    )


async def decay_home_orders(min_decay: int = 20, max_decay: int = 60) -> None:
    """Randomly decrease all HomeOrder records. Called nightly by scheduler."""
    import random
    db = await database.get_db()
    rows = await db.fetch("SELECT chat_id FROM HomeOrder")
    for row in rows:
        delta = random.randint(min_decay, max_decay)
        await update_home_order(row["chat_id"], -delta)


async def reset_home_orders(score: int = 20) -> None:
    """Set all HomeOrder records to score. Called weekly (Monday) by scheduler."""
    db = await database.get_db()
    await db.execute("UPDATE HomeOrder SET order_score=$1", score)
