from app.i18n import group_language
import logging

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from app.i18n import personal, tr
from app.utils.helpers import accessible_message, safe_edit_text
from .cat_service import play_cat

router = Router()
logger = logging.getLogger(__name__)

# Track last bot message per user to edit instead of sending new (command path)
_last_cat_msg: dict[tuple[int, int], int] = {}


@group_language()
async def _send_cat(message: Message, bot: Bot, user_id: int, action: str):
    """Command path: delete previous message, send new."""
    chat_id = message.chat.id
    text = await play_cat(chat_id, user_id, action)

    key = (chat_id, user_id)
    prev_id = _last_cat_msg.get(key)
    if prev_id:
        try:
            await bot.delete_message(chat_id, prev_id)
        except Exception:
            pass
    sent = await message.answer(text)
    _last_cat_msg[key] = sent.message_id


@group_language()
async def _edit_cat(callback: CallbackQuery, action: str):
    """Callback path: edit the callback message, use correct user_id."""
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    try:
        text = await play_cat(
            callback.message.chat.id, callback.from_user.id, action,
        )
        await safe_edit_text(callback.message, text, reply_markup=None)
    except Exception as e:
        logger.error("Error in cat %s chat=%s: %s", action, callback.message.chat.id, e)
    await callback.answer()


# ── Commands ──────────────────────────────────────────────────────────

@router.message(Command("cat"))
async def cmd_cat(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "feed")


@router.message(Command("cat_pet"))
async def cmd_cat_pet(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "pet")


@router.message(Command("cat_play"))
async def cmd_cat_play(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "play")


# ── Callbacks ─────────────────────────────────────────────────────────

@router.callback_query(F.data == "game:cat")
async def cb_cat(callback: CallbackQuery):
    await _edit_cat(callback, "feed")


@router.callback_query(F.data == "game:cat_pet")
async def cb_cat_pet(callback: CallbackQuery):
    await _edit_cat(callback, "pet")


@router.callback_query(F.data == "game:cat_play")
async def cb_cat_play(callback: CallbackQuery):
    await _edit_cat(callback, "play")
