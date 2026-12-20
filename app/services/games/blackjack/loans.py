from dataclasses import dataclass
from html import escape

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from app.texts.core import BUTTON_UNAVAILABLE
from app.texts import blackjack as texts
from app.db.repositories import blackjack as accounts
from app.utils.helpers import accessible_message, safe_edit_text
from .views import _borrow_kb

router = Router()
LOAN_AMOUNT = 1000


@dataclass
class Request:
    lender: int
    message_id: int | None = None
    processing: bool = False


class Loans:
    def __init__(self):
        self.pending: dict[tuple[int, int], Request] = {}


@router.callback_query(F.data == "bj:borrow")
async def borrow(callback: CallbackQuery, loans: Loans):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat = callback.message.chat.id
    player = callback.from_user.id
    if (chat, player) in loans.pending:
        return await callback.answer(texts.BJ_LOAN_ALREADY_PENDING, show_alert=True)
    lenders = await accounts.get_blackjack_lenders(chat, player, LOAN_AMOUNT)
    if not lenders:
        return await callback.answer(texts.BJ_NO_LENDERS, show_alert=True)
    buttons = []
    for lender in lenders:
        name = lender["first_name"] or lender["username"] or "???"
        buttons.append([InlineKeyboardButton(
            text=f"{name} 💰{lender['balance']}", callback_data=f"bj:borrow_from:{lender['user_id']}"
        )])
    buttons.append([InlineKeyboardButton(text="❌ Отмена", callback_data="bj:borrow_cancel")])
    await safe_edit_text(callback.message, texts.BJ_LOAN_CHOOSE,
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data == "bj:borrow_cancel")
async def cancel(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, texts.BJ_BALANCE_ZERO, reply_markup=_borrow_kb())
    await callback.answer()


def display_name(callback: CallbackQuery):
    return escape(callback.from_user.first_name or callback.from_user.username or "Кто-то")


@router.callback_query(F.data.startswith("bj:borrow_from:"))
async def request_loan(callback: CallbackQuery, bot: Bot, loans: Loans):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat, player = callback.message.chat.id, callback.from_user.id
    lender = int(callback.data.split(":")[2])
    key = chat, player
    if key in loans.pending:
        return await callback.answer(texts.BJ_LOAN_ALREADY_PENDING, show_alert=True)
    if player == lender:
        return await callback.answer("Выбери другого игрока.", show_alert=True)
    suffix = f"{chat}:{player}:{lender}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="💸 Швырнуть деньги на пол", callback_data=f"bj:la:{suffix}"),
        InlineKeyboardButton(text="🚪 Хлопнуть дверью", callback_data=f"bj:ld:{suffix}"),
    ]])
    request = loans.pending[key] = Request(lender)
    try:
        sent = await bot.send_message(
            chat, texts.BJ_LOAN_INCOMING.format(requester=display_name(callback)), reply_markup=kb
        )
        request.message_id = sent.message_id
    finally:
        if request.message_id is None:
            del loans.pending[key]
    await safe_edit_text(callback.message, texts.BJ_LOAN_REQUEST_SENT, reply_markup=None)
    await callback.answer()


@router.callback_query(F.data.startswith("bj:la:"))
@router.callback_query(F.data.startswith("bj:ld:"))
async def respond(callback: CallbackQuery, bot: Bot, loans: Loans):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    _, action, *ids = callback.data.split(":")
    chat, player, lender = map(int, ids)
    if callback.from_user.id != lender or callback.message.chat.id != chat:
        return await callback.answer("Это не твой запрос.", show_alert=True)
    key = chat, player
    request = loans.pending.get(key)
    if (not request or request.processing or request.lender != lender
            or request.message_id != callback.message.message_id):
        return await callback.answer("Запрос уже обработан.", show_alert=True)

    request.processing = True
    try:
        if action == "la":
            if not await accounts.transfer_blackjack_credits(chat, lender, player, LOAN_AMOUNT):
                return await callback.answer(texts.BJ_LOAN_NO_FUNDS, show_alert=True)
            reply, notice = texts.BJ_LOAN_ACCEPTED_LENDER, texts.BJ_LOAN_ACCEPTED_BORROWER
        else:
            reply, notice = texts.BJ_LOAN_DECLINED_LENDER, texts.BJ_LOAN_DECLINED_BORROWER
        del loans.pending[key]
    finally:
        request.processing = False
    await callback.answer()
    await safe_edit_text(callback.message, reply, reply_markup=None)
    await bot.send_message(chat, notice.format(lender=display_name(callback)))
