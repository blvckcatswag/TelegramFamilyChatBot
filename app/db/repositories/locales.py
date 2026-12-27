import logging

from app.db import database
from app.i18n import telegram_locale


async def preference(user_id: int) -> str:
    db = await database.get_db()
    return await db.fetchval("SELECT locale FROM UserLocale WHERE user_id=$1", user_id) or "auto"


async def user_locale(
    user_id: int, code: str | None = None, *, conn=None, remember: bool = False,
) -> str:
    """Запоминаем язык Telegram только из обновления с известным кодом."""
    db = conn or await database.get_db()
    row = await db.fetchrow(
        "SELECT locale, telegram_locale FROM UserLocale WHERE user_id=$1", user_id,
    )
    stored = row["telegram_locale"] if row else None
    if remember and code and telegram_locale(code) != stored:
        await db.execute(
            """INSERT INTO UserLocale (user_id, telegram_locale) VALUES ($1,$2)
               ON CONFLICT(user_id) DO UPDATE SET telegram_locale=excluded.telegram_locale""",
            user_id, telegram_locale(code),
        )
    if row and row["locale"]:
        return row["locale"]
    if code or stored:
        return telegram_locale(code or stored)
    # До первого обновления после миграции доступна только история чатов.
    previous = await db.fetchval(
        """SELECT language_code FROM "User" WHERE user_id=$1 AND language_code IS NOT NULL
           ORDER BY last_seen_at DESC NULLS LAST, id DESC LIMIT 1""", user_id,
    )
    return telegram_locale(previous)


async def destination_locale(chat_id: int) -> str:
    if chat_id > 0:
        return await user_locale(chat_id)
    db = await database.get_db()
    return await db.fetchval("SELECT locale FROM Settings WHERE chat_id=$1", chat_id) or "ru"


async def delivery_locale(chat_id: int) -> str:
    """При сбое чтения настроек уведомление всё равно должно уйти."""
    try:
        return await destination_locale(chat_id)
    except Exception as error:  # noqa: BLE001 — доставка важнее выбора языка
        logging.getLogger(__name__).warning("Locale lookup failed (%s)", type(error).__name__)
        return "ru"


async def set_personal(user_id: int, locale: str) -> None:
    db = await database.get_db()
    if locale == "auto":
        await db.execute("UPDATE UserLocale SET locale=NULL WHERE user_id=$1", user_id)
    elif locale in ("ru", "uk"):
        await db.execute(
            """INSERT INTO UserLocale (user_id, locale) VALUES ($1,$2)
               ON CONFLICT(user_id) DO UPDATE SET locale=excluded.locale""", user_id, locale,
        )
    else:
        raise ValueError("Unknown locale")


async def set_group(chat_id: int, actor: int, locale: str) -> bool:
    if chat_id >= 0 or locale not in ("ru", "uk"):
        return False
    db = await database.get_db()
    async with db.transaction() as conn:
        if db.is_postgres:
            await conn.fetchval("SELECT chat_id FROM Chat WHERE chat_id=$1 FOR UPDATE", chat_id)
        return bool(await conn.fetchval(
            """UPDATE Settings SET locale=$3 WHERE chat_id=$1 AND EXISTS (
                   SELECT 1 FROM "User" WHERE chat_id=$1 AND user_id=$2 AND role='owner'
               ) RETURNING chat_id""", chat_id, actor, locale,
        ))
