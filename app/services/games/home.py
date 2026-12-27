from app.i18n import game
from app.i18n import group_language
import logging
import random
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, Message,
)

from app.i18n import personal, tr
from app.db.repositories import home as home_repo
from app.db.repositories import settings as settings_repo
from app.utils.helpers import accessible_message, today_str, progress_bar, safe_edit_text
from app.texts.games import GAMES_DISABLED
from app.texts.home import HOME_ACTIONS, HOME_ORDER_MAX_COMMENT, HOME_ORDER_FULL_PHRASES
from .home_service import _build_status, perform_action

router = Router()
logger = logging.getLogger(__name__)

# Last home status message per chat (shared game — track per chat, not per user)
_last_home_msg: dict[int, int] = {}


def _home_inline_kb(done_today: set[str]) -> InlineKeyboardMarkup:
    """Inline buttons for the inline games menu path."""
    items = list(HOME_ACTIONS.items())
    rows = []
    for i in range(0, len(items), 2):
        row = []
        for key, (emoji, label) in items[i:i + 2]:
            if key in done_today:
                row.append(InlineKeyboardButton(
                    text=f"✅ {game(label)}", callback_data=f"home:done:{key}",
                ))
            else:
                row.append(InlineKeyboardButton(
                    text=f"{emoji} {game(label)}", callback_data=f"home:{key}",
                ))
        rows.append(row)
    rows.append([InlineKeyboardButton(text=tr("games.home.home_inline_kb"), callback_data="menu:games")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@group_language()
async def _do_home_action(message: Message, action: str) -> None:
    if message.from_user is None:
        return
    text, done = await perform_action(message.chat.id, message.from_user.id, action)
    if done is None:
        await message.answer(text)
    else:
        await _send_or_edit(message.chat.id, message, text)


async def _send_or_edit(chat_id: int, message: Message, text: str) -> None:
    prev_id = _last_home_msg.get(chat_id)
    if prev_id and message.bot is not None:
        try:
            await message.bot.edit_message_text(text, chat_id=chat_id, message_id=prev_id, parse_mode="HTML")
            return
        except Exception:
            pass
    sent = await message.answer(text, parse_mode="HTML")
    _last_home_msg[chat_id] = sent.message_id


# ── Inline games menu path ─────────────────────────────────────────────

@router.callback_query(F.data == "game:home")
@group_language()
async def cb_home(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    s = await settings_repo.get_settings(chat_id)
    if not s.get("games_enabled"):
        await callback.answer(game(GAMES_DISABLED, locale=personal.get()), show_alert=True)
        return

    order = await home_repo.get_home_order(chat_id)
    if order >= 100:
        phrase = game(random.choice(HOME_ORDER_FULL_PHRASES))
        await safe_edit_text(
            callback.message,
            tr(
                "games.home.cb_home",
                order_bar=progress_bar(order),
                comment=game(HOME_ORDER_MAX_COMMENT),
                phrase=phrase,
            ),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=tr("games.home.home_inline_kb"), callback_data="menu:games")]
            ]),
            parse_mode="HTML",
        )
        await callback.answer()
        return

    done_today = await home_repo.get_home_actions_today(chat_id, user_id, today_str())
    text = _build_status(order, done_today)
    await safe_edit_text(callback.message, text, reply_markup=_home_inline_kb(done_today), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("home:"))
@group_language()
async def cb_home_action(callback: CallbackQuery):
    # A shared button may be marked done for a different player or day.
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    action = callback.data[5:].removeprefix("done:")
    if action not in HOME_ACTIONS:
        await callback.answer()
        return
    try:
        text, done = await perform_action(callback.message.chat.id, callback.from_user.id, action)
        if done is None:
            await callback.answer(text, show_alert=True)
            return
        await safe_edit_text(callback.message, text, reply_markup=_home_inline_kb(done), parse_mode="HTML")
    except Exception:
        logger.exception("Error in home action chat=%s", callback.message.chat.id)
    await callback.answer()


@router.message(Command("home"))
@group_language()
async def cmd_home(message: Message):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id

    s = await settings_repo.get_settings(chat_id)
    if not s.get("games_enabled"):
        await message.answer(game(GAMES_DISABLED))
        return

    order = await home_repo.get_home_order(chat_id)
    done_today = await home_repo.get_home_actions_today(chat_id, user_id, today_str())
    text = _build_status(order, done_today)
    sent = await message.answer(text, parse_mode="HTML")
    _last_home_msg[chat_id] = sent.message_id
