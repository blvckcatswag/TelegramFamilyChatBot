"""Rules shared by chat games."""
import logging
from datetime import datetime, timedelta, timezone
from html import escape
from math import ceil

from aiogram import Bot
from aiogram.types import ChatPermissions

from app.db.repositories import mutes
from app.utils.helpers import now_kyiv

logger = logging.getLogger(__name__)


def cooldown(last: str | None, minutes: int) -> int | None:
    if not last:
        return None
    started = datetime.fromisoformat(last)
    # SQLite datetime('now') stores UTC without an offset.
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    remaining = (started + timedelta(minutes=minutes) - now_kyiv()).total_seconds()
    return ceil(remaining / 60) if remaining > 0 else None


async def apply_mute(bot: Bot, chat_id: int, user_id: int, minutes: int,
                     reason: str, name: str = "") -> str:
    """Do not penalize a player when membership cannot be verified."""
    try:
        member = await bot.get_chat_member(chat_id, user_id)
        if member.status in ("creator", "administrator"):
            return "ℹ️ Мут не применён (проигравший — админ/владелец чата)."
        if member.status != "member":
            return "ℹ️ Мут не применён — у игрока уже есть ограничения или он покинул чат."
        until = now_kyiv() + timedelta(minutes=minutes)
        existing = await mutes.get_active_mute_until(chat_id, user_id)
        if existing and existing >= until:
            return "ℹ️ Мут не изменён — уже действует более длинный."
        await bot.restrict_chat_member(
            chat_id, user_id, permissions=ChatPermissions(can_send_messages=False), until_date=until,
        )
    except Exception:
        logger.warning("Could not apply %s mute", reason, exc_info=True)
        return "ℹ️ Мут не применён."
    try:
        await mutes.log_mute(chat_id, user_id, reason, until.isoformat())
    except Exception:
        logger.exception("Failed to record %s mute", reason)
    label = f"{escape(name)} в муте" if name else "Мут"
    return f"🔇 {label} на {minutes} мин."
