"""Rules shared by chat games."""
import logging
from datetime import datetime, timedelta, timezone
from html import escape
from math import ceil

from aiogram import Bot
from aiogram.types import ChatPermissions

from app.db.repositories import mutes
from app.i18n import tr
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
            return tr("games.common.apply_mute")
        if member.status != "member":
            return tr("games.common.apply_mute_2")
    except Exception:
        logger.warning("Could not verify %s participant", reason, exc_info=True)
        return tr("games.common.apply_mute_4")
    failure = await mute_member(bot, chat_id, user_id, minutes, reason)
    if failure:
        return failure
    label = tr(
        "games.common.apply_mute_5",
        escape_name=escape(name),
    ) if name else tr("games.common.apply_mute_6")
    return tr("games.common.apply_mute_7", label=label, minutes=minutes)


async def mute_member(bot: Bot, chat_id: int, user_id: int, minutes: int, reason: str) -> str | None:
    """Для проверенного участника возвращает причину отказа или None при успехе."""
    try:
        until = now_kyiv() + timedelta(minutes=minutes)
        existing = await mutes.get_active_mute_until(chat_id, user_id)
        if existing and existing >= until:
            return tr("games.common.apply_mute_3")
        await bot.restrict_chat_member(
            chat_id, user_id, permissions=ChatPermissions(can_send_messages=False), until_date=until,
        )
    except Exception:
        logger.warning("Could not apply %s mute", reason, exc_info=True)
        return tr("games.common.apply_mute_4")
    try:
        await mutes.log_mute(chat_id, user_id, reason, until.isoformat())
    except Exception:
        logger.exception("Failed to record %s mute", reason)
    return None
