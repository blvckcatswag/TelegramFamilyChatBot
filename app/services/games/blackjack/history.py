"""Персональная история. Меню игры и активный стол остаются на своих сообщениях."""
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.db.repositories import blackjack_history
from app.i18n import tr
from app.utils.helpers import accessible_message, safe_edit_text

from .history_views import render

router = Router(name="blackjack_history")


async def _open(message: Message, user_id: int) -> None:
    page = await blackjack_history.read(message.chat.id, user_id)
    if page is None:
        await message.answer(tr("history.empty"))
        return
    text, markup = render(page, user_id)
    await message.answer(text, reply_markup=markup, parse_mode="HTML")


@router.message(Command("history"))
async def history(message: Message) -> None:
    if message.from_user and not message.sender_chat:
        await _open(message, message.from_user.id)


@router.callback_query(F.data == "bj:history")
async def open_history(callback: CallbackQuery) -> None:
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable"))
        return
    await callback.answer()
    await _open(callback.message, callback.from_user.id)


@router.callback_query(F.data.regexp(r"^bh:[0-9]{1,19}:[1-9][0-9]{0,18}:[0-6]$"))
async def navigate(callback: CallbackQuery) -> None:
    if not accessible_message(callback.message) or not callback.data:
        await callback.answer(tr("core.unavailable"))
        return
    _, owner, entry, detail = callback.data.split(":")
    if int(owner) != callback.from_user.id:
        await callback.answer(tr("history.foreign"), show_alert=True)
        return
    # Подделанная кнопка не должна позволить отредактировать произвольное сообщение бота.
    keyboard = callback.message.reply_markup
    if not keyboard or int(entry) >= 2**63 or not any(
        b.callback_data == callback.data for row in keyboard.inline_keyboard for b in row
    ):
        await callback.answer(tr("history.expired"))
        return
    page = await blackjack_history.read(callback.message.chat.id, callback.from_user.id, int(entry))
    if page is None or int(detail) > len(page.receipt["players"]):
        await callback.answer(tr("history.expired"))
        return
    text, markup = render(page, callback.from_user.id, int(detail))
    await callback.answer()
    await safe_edit_text(callback.message, text, reply_markup=markup, parse_mode="HTML")
