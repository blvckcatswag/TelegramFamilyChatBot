import logging

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup,
    LabeledPrice, Message, PreCheckoutQuery,
)

from app.db.repositories.locales import delivery_locale
from app.i18n import personal, tr
from app.utils.helpers import accessible_message
from app.config import settings as cfg
from app.bot.keyboards.reply import answer_menu, kb_start

router = Router()
logger = logging.getLogger(__name__)

STARS_OPTIONS = [5, 10, 25, 50, 100]


class DonateForm(StatesGroup):
    waiting_custom_amount = State()


def _donate_kb() -> InlineKeyboardMarkup:
    row1 = [
        InlineKeyboardButton(text=f"{a} ⭐", callback_data=f"donate:stars:{a}")
        for a in STARS_OPTIONS[:3]
    ]
    row2 = [
        InlineKeyboardButton(text=f"{a} ⭐", callback_data=f"donate:stars:{a}")
        for a in STARS_OPTIONS[3:]
    ]
    row2.append(InlineKeyboardButton(text=tr("donate.donate_kb"), callback_data="donate:stars:custom"))
    return InlineKeyboardMarkup(inline_keyboard=[
        row1,
        row2,
        [InlineKeyboardButton(text=tr("donate.donate_kb_2"), callback_data="donate:crypto")],
    ])


async def _send_stars_invoice(chat_id: int, amount: int, bot) -> None:
    await bot.send_invoice(
        chat_id=chat_id,
        title=tr("donate.send_stars_invoice"),
        description=tr("donate.send_stars_invoice_2", amount=amount),
        payload=f"donation_{amount}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=tr("donate.send_stars_invoice_3"), amount=amount)],
    )


async def cmd_donate(message: Message) -> None:
    await message.answer(
        tr("donate.cmd_donate"),
        reply_markup=_donate_kb(),
        parse_mode="HTML",
    )


@router.message(Command("donate"))
async def cmd_donate_command(message: Message) -> None:
    await cmd_donate(message)


@router.callback_query(F.data.regexp(r"^donate:stars:\d+$"))
async def cb_donate_stars(callback: CallbackQuery) -> None:
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    amount = int(callback.data.split(":")[2])
    await _send_stars_invoice(callback.message.chat.id, amount, callback.bot)
    await callback.answer()


@router.callback_query(F.data == "donate:stars:custom")
async def cb_donate_custom(callback: CallbackQuery, state: FSMContext) -> None:
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await state.set_state(DonateForm.waiting_custom_amount)
    await callback.message.answer(tr("donate.cb_donate_custom"))
    await callback.answer()


@router.message(DonateForm.waiting_custom_amount)
async def process_custom_amount(message: Message, state: FSMContext) -> None:
    if not message.text or not message.text.strip().isdigit():
        await message.answer(tr("donate.process_custom_amount"))
        return
    amount = int(message.text.strip())
    if not (1 <= amount <= 2500):
        await message.answer(tr("donate.process_custom_amount_2"))
        return
    await state.clear()
    await _send_stars_invoice(message.chat.id, amount, message.bot)


@router.callback_query(F.data == "donate:crypto")
async def cb_donate_crypto(callback: CallbackQuery) -> None:
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await callback.message.answer(
        tr("donate.cb_donate_crypto", usdt_address=cfg.CRYPTO_USDT_TRC20, ton_address=cfg.CRYPTO_TON),
        parse_mode="HTML",
    )
    await callback.answer()


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery) -> None:
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def on_successful_payment(message: Message) -> None:
    if message.from_user is None or message.successful_payment is None:
        return
    stars = message.successful_payment.total_amount
    logger.info("Donation: %s stars from user %s", stars, message.from_user.id)

    await answer_menu(
        message,
        tr("donate.on_successful_payment", stars=stars),
        reply_markup=kb_start(),
    )

    if cfg.SUPERADMIN_ID and message.bot is not None:
        user = message.from_user
        user_info = f"@{user.username}" if user.username else user.first_name
        try:
            await message.bot.send_message(
                cfg.SUPERADMIN_ID,
                tr(
                    "donate.on_successful_payment_2",
                    locale=await delivery_locale(cfg.SUPERADMIN_ID),
                    user_info=user_info,
                    user_id=user.id,
                    stars=stars,
                ),
                parse_mode="HTML",
            )
        except Exception:
            logger.exception("Не удалось уведомить суперадмина о донате")
