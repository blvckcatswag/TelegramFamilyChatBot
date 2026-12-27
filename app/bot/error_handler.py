from app.db.repositories.locales import delivery_locale
from app.i18n import tr
import logging
import traceback
from html import escape

import sentry_sdk
from aiogram import Bot, Router
from aiogram.exceptions import TelegramMigrateToChat
from aiogram.types import ErrorEvent

from app.db.repositories import chats as chats_repo
from app.config import settings as cfg


logger = logging.getLogger(__name__)
router = Router()


@router.error()
async def global_error_handler(event: ErrorEvent, bot: Bot) -> None:
    """Catch all unhandled handler exceptions, log them and notify superadmin."""
    exc = event.exception

    if isinstance(exc, TelegramMigrateToChat):
        old_chat_id = None
        update = event.update
        if update.message:
            old_chat_id = update.message.chat.id
        elif update.callback_query and update.callback_query.message:
            old_chat_id = update.callback_query.message.chat.id
        new_chat_id = exc.migrate_to_chat_id
        if old_chat_id and new_chat_id:
            logger.info("Chat migrated: %s -> %s, updating DB", old_chat_id, new_chat_id)
            try:
                await chats_repo.migrate_chat(old_chat_id, new_chat_id)
                logger.info("Chat migration complete: %s -> %s", old_chat_id, new_chat_id)
            except Exception:
                logger.exception("Failed to migrate chat %s -> %s", old_chat_id, new_chat_id)
        return

    frames = traceback.extract_tb(exc.__traceback__)
    locations = [f"{frame.name}:{frame.lineno}" for frame in frames[-10:]]
    summary = "\n".join([type(exc).__name__, *locations])
    # Передаём исключение напрямую. exc_info в локальном логе раскрыл бы текст сообщения.
    sentry_sdk.capture_exception(exc)
    logger.warning("Unhandled exception: %s", summary)
    if not cfg.SUPERADMIN_ID:
        return

    text = tr(
        "bot.error_handler.global_error_handler",
        locale=await delivery_locale(cfg.SUPERADMIN_ID),
        escape_summary=escape(summary),
    )

    try:
        await bot.send_message(cfg.SUPERADMIN_ID, text)
    except Exception:
        logger.exception("Failed to send error notification to superadmin")
