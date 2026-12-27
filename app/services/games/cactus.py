from app.i18n import group_language
import logging

from aiogram import Router, F, Bot
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery

from app.i18n import personal, tr
from app.config import settings as cfg
from app.utils.helpers import accessible_message, safe_edit_text
from .cactus_service import water
from .common import apply_mute

router = Router()
logger = logging.getLogger(__name__)

# Track last bot message per user to edit instead of sending new (command/reply-kb path)
_last_cactus_msg: dict[tuple[int, int], int] = {}


async def _build_cactus_response(chat_id: int, user_id: int, bot: Bot) -> str:
    text, penalty = await water(chat_id, user_id)
    if penalty:
        result = await apply_mute(bot, chat_id, user_id, cfg.CACTUS_MUTE_MINUTES, "cactus")
        text += f"\n{result}"
    return text


@group_language()
async def play_cactus(message: Message, bot: Bot):
    """Command / reply-keyboard path: delete previous message, send new."""
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id
    text = await _build_cactus_response(chat_id, user_id, bot)

    key = (chat_id, user_id)
    prev_id = _last_cactus_msg.get(key)
    if prev_id:
        try:
            await bot.delete_message(chat_id, prev_id)
        except Exception:
            pass
    sent = await message.answer(text)
    _last_cactus_msg[key] = sent.message_id


@router.message(Command("cactus"))
async def cmd_cactus(message: Message, bot: Bot):
    await play_cactus(message, bot)


@router.callback_query(F.data == "game:cactus")
@group_language()
async def cb_cactus(callback: CallbackQuery, bot: Bot):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    try:
        text = await _build_cactus_response(
            callback.message.chat.id, callback.from_user.id, bot,
        )
        await safe_edit_text(callback.message, text, reply_markup=None)
    except Exception as e:
        logger.error("Error in cactus callback chat=%s: %s", callback.message.chat.id, e)
    await callback.answer()
