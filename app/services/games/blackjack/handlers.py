import logging
from asyncio import sleep
from uuid import uuid4

import sentry_sdk
from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from app.texts.core import BUTTON_UNAVAILABLE
from app.db.repositories import settings
from app.db.repositories.blackjack import InsufficientFunds
from app.texts.games import GAMES_DISABLED
from app.texts.blackjack import BJ_BALANCE_ZERO, BJ_TIMEOUT
from app.utils.helpers import accessible_message, safe_edit_text
from . import table_store
from .engine import STAKES
from .service import BlackjackService, InvalidMove, Session
from .views import _borrow_kb, _play_again_kb, cancellation_text, render_menu, render_offer, render_round

router = Router()
logger = logging.getLogger(__name__)


async def _ack(callback: CallbackQuery, text: str | None = None, *, alert: bool = False) -> None:
    try:
        await callback.answer(text, show_alert=alert)
    except TelegramAPIError:
        # Ошибка подтверждения кнопки не должна прерывать показ уже сделанного хода.
        logger.warning("Не удалось подтвердить кнопку блэкджека")


async def _display(message: Message, callback: CallbackQuery | None,
                   text: str, keyboard: InlineKeyboardMarkup, *, edit: bool = False) -> int | None:
    """Повторяем только запрос к Telegram, не ход и не списание ставки."""
    remaining = 60
    for attempt in range(3):
        try:
            if callback is None and not edit:
                sent = await message.answer(text, reply_markup=keyboard, parse_mode="HTML")
                return sent.message_id
            await safe_edit_text(message, text, reply_markup=keyboard, parse_mode="HTML")
            if callback and not attempt:
                await _ack(callback)
            return message.message_id
        except TelegramRetryAfter as exc:
            delay = max(1, exc.retry_after)
            retry = attempt < 2 and delay <= remaining
            if callback and not attempt:
                notice = (f"Telegram ограничил обновления. Повторю через {delay} с."
                          if retry else f"Пауза Telegram. Попробуй снова через {delay} с.")
                await _ack(callback, notice)
            if not retry:
                sentry_sdk.capture_exception(exc, level="warning")
                logger.warning("Лимит Telegram в блэкджеке, пауза %s с", delay)
                return None
            remaining -= delay
            await sleep(delay)
    return None


async def show_timeout(bot: Bot, chat_id: int, message_id: int):
    try:
        await bot.edit_message_text(
            BJ_TIMEOUT, chat_id=chat_id, message_id=message_id, reply_markup=_play_again_kb()
        )
    except TelegramAPIError:
        logger.warning("Could not display blackjack timeout", exc_info=True)


@router.message(Command("blackjack"))
@router.callback_query(F.data == "game:blackjack")
async def cmd_blackjack(event: Message | CallbackQuery, blackjack: BlackjackService):
    if isinstance(event, Message) and event.sender_chat:
        return await event.answer("Для игры отправь команду от своего имени.")
    if event.from_user is None:
        return
    if isinstance(event, CallbackQuery):
        if not accessible_message(event.message):
            await event.answer(BUTTON_UNAVAILABLE)
            return
        callback = event
        message = event.message
    else:
        callback = None
        message = event
    key = message.chat.id, event.from_user.id

    async def notify(text: str):
        if callback:
            await _ack(callback, text, alert=True)
        else:
            await message.answer(text)

    if not (await settings.get_settings(key[0])).get("games_enabled"):
        return await notify(GAMES_DISABLED)
    if not blackjack.reserve(key, message.message_id if callback else None):
        if callback is None and key in blackjack.sessions:
            try:
                text, kb = render_offer(*blackjack.offer(key))
            except InvalidMove as error:
                return await notify(str(error))
            return await _display(message, None, text, kb)
        return await notify("🃏 У тебя уже идёт игра или это сообщение занято.")
    try:
        if callback and key[0] < 0:
            table = await table_store.lookup(key[0])
            if table and table.mid == message.message_id:
                return await notify("Эта карточка принадлежит общему столу.")
        profile = await blackjack.accounts.get_blackjack_profile(*key)
        balance = profile["balance"]
        if balance <= 0:
            text, kb = BJ_BALANCE_ZERO, _borrow_kb()
        elif balance < 2:
            return await notify(f"💰 Баланс {balance}💰 — слишком мало для ставки. Получи /weekly")
        else:
            menu_id = uuid4().hex[:12]
            text, kb = render_menu(profile, menu_id)
        message_id = await _display(message, callback, text, kb)
        if balance > 0 and message_id is not None:
            blackjack.open(key, message_id, menu_id=menu_id)
    finally:
        blackjack.release(key)


@router.callback_query(F.data.startswith("bj:resume:"))
@router.callback_query(F.data.startswith("bj:cancel:"))
async def manage_game(callback: CallbackQuery, blackjack: BlackjackService):
    if not callback.data or not accessible_message(callback.message):
        return await _ack(callback, BUTTON_UNAVAILABLE)
    message = callback.message
    key = message.chat.id, callback.from_user.id
    _, action, token = callback.data.split(":", 2)

    async def display(session: Session):
        if session.game:
            if blackjack.escrow:
                balance = await blackjack.escrow.solo_balance(*key, session.game.stake)
            else:
                balance = (await blackjack.accounts.get_blackjack_profile(*key))["balance"]
            text, kb = render_round(session.game, None, balance)
        else:
            profile = await blackjack.accounts.get_blackjack_profile(*key)
            text, kb = render_menu(profile, session.menu_id or uuid4().hex[:12])
        return await _display(message, callback, text, kb)

    try:
        if action == "cancel":
            amount = await blackjack.cancel(key, token)
            text = cancellation_text(amount)
            await _ack(callback, text, alert=True)
            try:
                await safe_edit_text(message, text, reply_markup=None)
            except TelegramAPIError:
                logger.warning("Не удалось убрать кнопки после отмены блэкджека", exc_info=True)
        else:
            await blackjack.resume(key, token, display)
    except InvalidMove as error:
        await _ack(callback, str(error), alert=True)
    except TelegramAPIError:
        logger.warning("Не удалось перенести карточку блэкджека", exc_info=True)
        await _ack(callback, "Не удалось показать игру. Повтори /blackjack.", alert=True)


@router.callback_query(F.data.startswith("bj:stake:"))
@router.callback_query(F.data.in_({"bj:hit", "bj:stand", "bj:double"}))
async def play(callback: CallbackQuery, blackjack: BlackjackService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    _, action, *args = callback.data.split(":")
    key = callback.message.chat.id, callback.from_user.id
    stake = int(args[0]) if len(args) == 1 and args[0] in {str(s) for s in STAKES} else 0
    try:
        state = await blackjack.move(key, callback.message.message_id, action, stake)
    except InsufficientFunds:
        return await _ack(callback, "Баланс изменился, попробуй снова.", alert=True)
    except InvalidMove as error:
        await _ack(callback, str(error), alert=True)
        return
    with blackjack.updating_display(key, callback.message.message_id):
        text, keyboard = render_round(*state)
        if await _display(callback.message, callback, text, keyboard) is not None:
            blackjack.display_updated(key)
