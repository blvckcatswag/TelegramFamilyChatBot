from datetime import datetime

from app.db import database
from app.db.repositories._rows import optional_record, record
from app.db.repositories.locales import user_locale
from app.models.identity import User


async def get_or_create_user(user_id: int, chat_id: int, username: str | None = None,
                             first_name: str | None = None, role: str = "user",
                             last_name: str | None = None, language_code: str | None = None,
                             is_premium: bool = False) -> User:
    db = await database.get_db()
    row = await db.fetchrow(
        'SELECT * FROM "User" WHERE user_id=$1 AND chat_id=$2', user_id, chat_id
    )
    if row:
        await db.execute(
            """UPDATE "User"
               SET username=COALESCE($1,username),
                   first_name=COALESCE($2,first_name),
                   last_name=$3,
                   language_code=COALESCE($4,language_code),
                   is_premium=$5,
                   last_seen_at=$6
               WHERE user_id=$7 AND chat_id=$8""",
            username, first_name, last_name, language_code, is_premium,
            datetime.utcnow(), user_id, chat_id,
        )
        return record(User, row)
    await db.execute(
        """INSERT INTO "User" (user_id, chat_id, username, first_name, last_name,
                               language_code, is_premium, role)
           VALUES ($1, $2, $3, $4, $5, $6, $7, $8)""",
        user_id, chat_id, username, first_name, last_name,
        language_code, is_premium, role,
    )
    row = await db.fetchrow('SELECT * FROM "User" WHERE user_id=$1 AND chat_id=$2', user_id, chat_id)
    return record(User, row)


async def get_user_by_username(chat_id: int, username: str) -> User | None:
    db = await database.get_db()
    return optional_record(User, await db.fetchrow(
        'SELECT * FROM "User" WHERE chat_id=$1 AND LOWER(username)=LOWER($2)',
        chat_id, username,
    ))


async def get_user_role(user_id: int, chat_id: int) -> str:
    db = await database.get_db()
    row = await db.fetchrow('SELECT role FROM "User" WHERE user_id=$1 AND chat_id=$2', user_id, chat_id)
    return row["role"] if row else "user"


async def set_user_role(user_id: int, chat_id: int, role: str) -> None:
    db = await database.get_db()
    await db.execute('UPDATE "User" SET role=$1 WHERE user_id=$2 AND chat_id=$3', role, user_id, chat_id)


async def assign_owner(chat_id: int, target_id: int, *, actor_id: int | None = None,
                       override: bool = False) -> bool:
    """No actor means initial registration. Lock the chat on PostgreSQL."""
    db = await database.get_db()
    async def apply(conn):
        if db.is_postgres:
            await conn.fetchval("SELECT chat_id FROM Chat WHERE chat_id=$1 FOR UPDATE", chat_id)
        owners = await conn.fetch(
            """SELECT user_id FROM "User" WHERE chat_id=$1 AND role='owner'""", chat_id)
        if actor_id is None:
            if owners:
                return False
        elif not override and not any(row["user_id"] == actor_id for row in owners):
            return False
        if not await conn.fetchval(
            'SELECT 1 FROM "User" WHERE chat_id=$1 AND user_id=$2', chat_id, target_id
        ):
            return False
        await conn.execute(
            """UPDATE "User" SET role=CASE WHEN user_id=$2 THEN 'owner' ELSE 'user' END
               WHERE chat_id=$1 AND (role='owner' OR user_id=$2)""", chat_id, target_id)
        if not owners:
            await conn.execute(
                "UPDATE Settings SET locale=$2 WHERE chat_id=$1 AND locale IS NULL",
                chat_id, await user_locale(target_id, conn=conn),
            )
        await conn.execute("UPDATE Chat SET owner_user_id=$2 WHERE chat_id=$1", chat_id, target_id)
        return True

    async with db.transaction() as conn:
        return await apply(conn)


async def get_user_count() -> int:
    db = await database.get_db()
    return await db.fetchval('SELECT COUNT(DISTINCT user_id) FROM "User"')
