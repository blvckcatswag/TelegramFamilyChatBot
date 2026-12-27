from dataclasses import dataclass
from html import escape

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from app.i18n import game, group_language, personal, tr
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
@group_language()
async def borrow(callback: CallbackQuery, loans: Loans):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat = callback.message.chat.id
    player = callback.from_user.id
    if (chat, player) in loans.pending:
        return await callback.answer(game(texts.BJ_LOAN_ALREADY_PENDING, locale=personal.get()), show_alert=True)
    lenders = await accounts.get_blackjack_lenders(chat, player, LOAN_AMOUNT)
    if not lenders:
        return await callback.answer(game(texts.BJ_NO_LENDERS, locale=personal.get()), show_alert=True)
    buttons = []
    for lender in lenders:
        name = lender["first_name"] or lender["username"] or "???"
        buttons.append([InlineKeyboardButton(
            text=f"{name} 💰{lender['balance']}", callback_data=f"bj:borrow_from:{lender['user_id']}"
        )])
    buttons.append([InlineKeyboardButton(text=tr("games.blackjack.loans.borrow"), callback_data="bj:borrow_cancel")])
    await safe_edit_text(callback.message, game(texts.BJ_LOAN_CHOOSE),
                         reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await callback.answer()


@router.callback_query(F.data == "bj:borrow_cancel")
@group_language()
async def cancel(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, game(texts.BJ_BALANCE_ZERO), reply_markup=_borrow_kb())
    await callback.answer()


def display_name(callback: CallbackQuery):
    return escape(callback.from_user.first_name or callback.from_user.username or tr("games.blackjack.loans.display_name"))


@router.callback_query(F.data.startswith("bj:borrow_from:"))
@group_language()
async def request_loan(callback: CallbackQuery, bot: Bot, loans: Loans):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat, player = callback.message.chat.id, callback.from_user.id
    lender = int(callback.data.split(":")[2])
    key = chat, player
    if key in loans.pending:
        return await callback.answer(game(texts.BJ_LOAN_ALREADY_PENDING, locale=personal.get()), show_alert=True)
    if player == lender:
        return await callback.answer(tr(
            "games.blackjack.loans.request_loan",
            locale=personal.get(),
        ), show_alert=True)
    suffix = f"{chat}:{player}:{lender}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=tr("games.blackjack.loans.request_loan_2"), callback_data=f"bj:la:{suffix}"),
        InlineKeyboardButton(text=tr("games.blackjack.loans.request_loan_3"), callback_data=f"bj:ld:{suffix}"),
    ]])
    request = loans.pending[key] = Request(lender)
    try:
        sent = await bot.send_message(
            chat, game(texts.BJ_LOAN_INCOMING).format(requester=display_name(callback)), reply_markup=kb
        )
        request.message_id = sent.message_id
    finally:
        if request.message_id is None:
            del loans.pending[key]
    await safe_edit_text(callback.message, game(texts.BJ_LOAN_REQUEST_SENT), reply_markup=None)
    await callback.answer()


@router.callback_query(F.data.startswith("bj:la:"))
@router.callback_query(F.data.startswith("bj:ld:"))
@group_language()
async def respond(callback: CallbackQuery, bot: Bot, loans: Loans):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    _, action, *ids = callback.data.split(":")
    chat, player, lender = map(int, ids)
    if callback.from_user.id != lender or callback.message.chat.id != chat:
        return await callback.answer(tr(
            "games.blackjack.loans.respond",
            locale=personal.get(),
        ), show_alert=True)
    key = chat, player
    request = loans.pending.get(key)
    if (not request or request.processing or request.lender != lender
            or request.message_id != callback.message.message_id):
        return await callback.answer(tr(
            "games.blackjack.loans.respond_2",
            locale=personal.get(),
        ), show_alert=True)

    request.processing = True
    try:
        if action == "la":
            if not await accounts.transfer_blackjack_credits(chat, lender, player, LOAN_AMOUNT):
                return await callback.answer(game(texts.BJ_LOAN_NO_FUNDS, locale=personal.get()), show_alert=True)
            reply, notice = game(texts.BJ_LOAN_ACCEPTED_LENDER), game(texts.BJ_LOAN_ACCEPTED_BORROWER)
        else:
            reply, notice = game(texts.BJ_LOAN_DECLINED_LENDER), game(texts.BJ_LOAN_DECLINED_BORROWER)
        del loans.pending[key]
    finally:
        request.processing = False
    await callback.answer()
    await safe_edit_text(callback.message, reply, reply_markup=None)
    await bot.send_message(chat, notice.format(lender=display_name(callback)))
