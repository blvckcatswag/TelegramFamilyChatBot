from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from app.bot.keyboards.inline import (
    back_to_menu_kb,
    reminder_delete_kb,
    reminders_menu_kb,
)
from app.i18n import group_language, personal, tr
from app.utils.helpers import (
    accessible_message,
    now_kyiv,
    safe_edit_reply_markup,
    safe_edit_text,
)

from .service import ReminderService, parse_reminder_time

router = Router()


class ReminderForm(StatesGroup):
    waiting_text = State()
    waiting_time = State()


@router.message(Command("remind"))
async def cmd_remind(message: Message, state: FSMContext):
    await state.set_state(ReminderForm.waiting_text)
    await message.answer(
        tr("reminders.cmd_remind"),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "remind:create")
@group_language()
async def cb_remind_create(callback: CallbackQuery, state: FSMContext):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await state.clear()
    await state.set_state(ReminderForm.waiting_text)
    await safe_edit_text(
        callback.message,
        tr("reminders.cmd_remind"),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(ReminderForm.waiting_text)
async def process_reminder_text(message: Message, state: FSMContext):
    if message.from_user is None:
        return
    text = message.text.strip() if message.text else ""
    if not text:
        await message.answer(tr("reminders.process_reminder_text"))
        return
    if len(text) > 500:
        await message.answer(tr("reminders.process_reminder_text_2", length=len(text)))
        return
    await state.update_data(text=text, chat_id=message.chat.id, user_id=message.from_user.id)
    await state.set_state(ReminderForm.waiting_time)
    await message.answer(
        tr("reminders.process_reminder_text_3"),
        parse_mode="HTML",
    )


@router.message(ReminderForm.waiting_time)
async def process_reminder_time(message: Message, state: FSMContext, reminder_service: ReminderService):
    if not message.text:
        await message.answer(tr("reminders.process_reminder_time"), parse_mode="HTML")
        return
    now = now_kyiv()
    run_at = parse_reminder_time(message.text, now)
    if not run_at:
        await message.answer(tr("reminders.process_reminder_time_2"))
        return

    if run_at <= now:
        await message.answer(
            tr("reminders.process_reminder_time_3"),
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    await state.clear()

    reminder_id = await reminder_service.create(
        data["chat_id"], data["user_id"], data["text"], run_at
    )

    if reminder_id is None:
        await message.answer(tr("reminders.process_reminder_time_4"))
        return

    await message.answer(
        tr(
            "reminders.process_reminder_time_5",
            reminder=escape(data['text']),
            when=run_at.strftime('%d.%m.%Y %H:%M'),
        ),
        reply_markup=back_to_menu_kb(),
    )


@router.message(Command("reminders"))
async def cmd_reminders(message: Message, reminder_service: ReminderService):
    reminders = await reminder_service.list_active(message.chat.id)
    if not reminders:
        await message.answer(tr("reminders.cmd_reminders"), reply_markup=back_to_menu_kb())
        return
    await message.answer(
        tr("reminders.cmd_reminders_2"),
        reply_markup=reminder_delete_kb(reminders), parse_mode="HTML",
    )


@router.callback_query(F.data == "remind:list")
@group_language()
async def cb_remind_list(callback: CallbackQuery, reminder_service: ReminderService):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    reminders = await reminder_service.list_active(callback.message.chat.id)
    if not reminders:
        await safe_edit_text(
            callback.message,
            tr("reminders.cmd_reminders"),
            reply_markup=reminders_menu_kb(),
        )
    else:
        await safe_edit_text(
            callback.message,
            tr("reminders.cmd_reminders_2"),
            reply_markup=reminder_delete_kb(reminders), parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("remind:del:"))
@group_language()
async def cb_remind_delete(callback: CallbackQuery, reminder_service: ReminderService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    reminder_id = int(callback.data.split(":")[2])
    chat_id = callback.message.chat.id
    if not await reminder_service.delete(reminder_id, chat_id, callback.from_user.id):
        await callback.answer(tr("reminders.cb_remind_delete", locale=personal.get()), show_alert=True)
        return

    reminders = await reminder_service.list_active(chat_id)
    if not reminders:
        await safe_edit_text(callback.message,
            tr("reminders.cb_remind_delete_2"),
            reply_markup=reminders_menu_kb(),
        )
    else:
        await safe_edit_reply_markup(callback.message, reply_markup=reminder_delete_kb(reminders))
    await callback.answer(tr("reminders.cb_remind_delete_3", locale=personal.get()))
