from html import escape
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from .service import ReminderService, parse_reminder_time
from app.texts.core import BUTTON_UNAVAILABLE
from app.bot.keyboards.inline import reminder_delete_kb, back_to_menu_kb, reminders_menu_kb
from app.utils.helpers import accessible_message, now_kyiv, safe_edit_text, safe_edit_reply_markup

router = Router()


class ReminderForm(StatesGroup):
    waiting_text = State()
    waiting_time = State()


@router.message(Command("remind"))
async def cmd_remind(message: Message, state: FSMContext):
    await state.set_state(ReminderForm.waiting_text)
    await message.answer(
        "📝 <b>Новое напоминание</b>\n\n"
        "Напиши текст напоминания:",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "remind:create")
async def cb_remind_create(callback: CallbackQuery, state: FSMContext):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await state.clear()
    await state.set_state(ReminderForm.waiting_text)
    await safe_edit_text(
        callback.message,
        "📝 <b>Новое напоминание</b>\n\n"
        "Напиши текст напоминания:",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(ReminderForm.waiting_text)
async def process_reminder_text(message: Message, state: FSMContext):
    if message.from_user is None:
        return
    text = message.text.strip() if message.text else ""
    if not text:
        await message.answer("❌ Текст напоминания не может быть пустым.")
        return
    if len(text) > 500:
        await message.answer(f"❌ Слишком длинный текст ({len(text)} символов). Максимум — 500.")
        return
    await state.update_data(text=text, chat_id=message.chat.id, user_id=message.from_user.id)
    await state.set_state(ReminderForm.waiting_time)
    await message.answer(
        "⏰ Когда напомнить?\n\n"
        "Формат: <code>DD.MM.YYYY HH:MM</code>\n"
        "Пример: <code>25.12.2026 09:00</code>\n\n"
        "Или просто время (сегодня или завтра): <code>18:30</code>",
        parse_mode="HTML",
    )


@router.message(ReminderForm.waiting_time)
async def process_reminder_time(message: Message, state: FSMContext, reminder_service: ReminderService):
    if not message.text:
        await message.answer("❌ Пожалуйста, отправь время текстом.\nПример: <code>25.12.2026 09:00</code>", parse_mode="HTML")
        return
    now = now_kyiv()
    run_at = parse_reminder_time(message.text, now)
    if not run_at:
        await message.answer("❌ Не понял время. Попробуй формат: DD.MM.YYYY HH:MM")
        return

    if run_at <= now:
        await message.answer(
            "❌ Эта дата уже прошла. Укажи дату в будущем.\n"
            "Пример: <code>25.12.2026 09:00</code>",
            parse_mode="HTML",
        )
        return

    data = await state.get_data()
    await state.clear()

    reminder_id = await reminder_service.create(
        data["chat_id"], data["user_id"], data["text"], run_at
    )

    if reminder_id is None:
        await message.answer("❌ Лимит напоминаний достигнут!")
        return

    await message.answer(
        f"✅ Напоминание создано!\n"
        f"📝 {escape(data['text'])}\n"
        f"⏰ {run_at.strftime('%d.%m.%Y %H:%M')} (Киев)",
        reply_markup=back_to_menu_kb(),
    )


@router.message(Command("reminders"))
async def cmd_reminders(message: Message, reminder_service: ReminderService):
    reminders = await reminder_service.list_active(message.chat.id)
    if not reminders:
        await message.answer("📋 Нет активных напоминаний.", reply_markup=back_to_menu_kb())
        return
    await message.answer(
        "📋 <b>Активные напоминания</b>\nНажми для удаления:",
        reply_markup=reminder_delete_kb(reminders), parse_mode="HTML",
    )


@router.callback_query(F.data == "remind:list")
async def cb_remind_list(callback: CallbackQuery, reminder_service: ReminderService):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    reminders = await reminder_service.list_active(callback.message.chat.id)
    if not reminders:
        await safe_edit_text(
            callback.message,
            "📋 Нет активных напоминаний.",
            reply_markup=reminders_menu_kb(),
        )
    else:
        await safe_edit_text(
            callback.message,
            "📋 <b>Активные напоминания</b>\nНажми для удаления:",
            reply_markup=reminder_delete_kb(reminders), parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("remind:del:"))
async def cb_remind_delete(callback: CallbackQuery, reminder_service: ReminderService):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    reminder_id = int(callback.data.split(":")[2])
    chat_id = callback.message.chat.id
    if not await reminder_service.delete(reminder_id, chat_id, callback.from_user.id):
        await callback.answer("Удалить напоминание может автор или владелец чата.", show_alert=True)
        return

    reminders = await reminder_service.list_active(chat_id)
    if not reminders:
        await safe_edit_text(callback.message,
            "✅ Удалено! Напоминаний больше нет.",
            reply_markup=reminders_menu_kb(),
        )
    else:
        await safe_edit_reply_markup(callback.message, reply_markup=reminder_delete_kb(reminders))
    await callback.answer("✅ Удалено")
