import logging
import math

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message,
)

from app.texts.core import BUTTON_UNAVAILABLE
from app.utils.helpers import accessible_message
from app.services.access import AccessPolicy
from app.db.repositories import feedback as feedback_repo
from app.config import settings as cfg

from app.bot.keyboards.reply import answer_menu, kb_start

router = Router()
logger = logging.getLogger(__name__)

PAGE_SIZE = 5

# Track processed media groups to avoid creating duplicate feedback
# when user sends multiple photos at once
_seen_media_groups: set[str] = set()

CATEGORIES = {
    "bug":       ("🐛", "Баг"),
    "idea":      ("💡", "Идея"),
    "complaint": ("😤", "Жалоба"),
}


class FeedbackForm(StatesGroup):
    waiting_content = State()


class SuperadminReplyForm(StatesGroup):
    waiting_text = State()


def _category_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🐛 Баг", callback_data="feedback:cat:bug"),
        InlineKeyboardButton(text="💡 Идея", callback_data="feedback:cat:idea"),
        InlineKeyboardButton(text="😤 Жалоба", callback_data="feedback:cat:complaint"),
    ]])


def _backlog_kb(items: list[dict], page: int, total: int) -> InlineKeyboardMarkup:
    rows = []
    for item in items:
        icon, label = CATEGORIES.get(item["category"], ("📣", item["category"]))
        who = f"@{item['username']}" if item["username"] else f"id{item['user_id']}"
        preview = (item["text"] or "[медиа]")[:50]
        rows.append([InlineKeyboardButton(
            text=f"{icon} #{item['id']} {who}: {preview}",
            callback_data="backlog:noop",
        )])
        rows.append([InlineKeyboardButton(
            text="✅ Закрыть",
            callback_data=f"backlog:close:{item['id']}",
        )])

    total_pages = max(1, math.ceil(total / PAGE_SIZE))
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="◀️", callback_data=f"backlog:page:{page - 1}"))
    nav.append(InlineKeyboardButton(text=f"{page + 1}/{total_pages}", callback_data="backlog:noop"))
    if (page + 1) * PAGE_SIZE < total:
        nav.append(InlineKeyboardButton(text="▶️", callback_data=f"backlog:page:{page + 1}"))
    rows.append(nav)
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def cmd_feedback(message: Message, state: FSMContext) -> None:
    await message.answer(
        "📣 <b>Обратная связь</b>\n\nВыбери тип:",
        reply_markup=_category_kb(),
        parse_mode="HTML",
    )


@router.message(Command("feedback"))
async def cmd_feedback_command(message: Message, state: FSMContext) -> None:
    await cmd_feedback(message, state)


@router.callback_query(F.data.startswith("feedback:cat:"))
async def cb_pick_category(callback: CallbackQuery, state: FSMContext) -> None:
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    cat = callback.data.split(":")[2]
    if cat not in CATEGORIES:
        await callback.answer("Неизвестная категория.", show_alert=True)
        return

    icon, label = CATEGORIES[cat]
    await state.set_state(FeedbackForm.waiting_content)
    await state.update_data(category=cat)

    await callback.message.edit_text(
        f"📣 <b>{icon} {label}</b>\n\n"
        "Отправь сообщение — текст, голосовое, фото, кружочек, что угодно.\n"
        "Для отмены: /cancel",
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(FeedbackForm.waiting_content)
async def process_feedback(message: Message, state: FSMContext) -> None:
    # Дедупликация медиагрупп: если юзер отправил 3 фото разом,
    # Telegram присылает 3 отдельных сообщения. Обрабатываем только первое,
    # остальные просто форвардим суперадмину.
    if message.from_user is None:
        return
    mg_id = message.media_group_id
    if mg_id:
        if mg_id in _seen_media_groups:
            if cfg.SUPERADMIN_ID:
                try:
                    await message.forward(cfg.SUPERADMIN_ID)
                except Exception:
                    pass
            return
        _seen_media_groups.add(mg_id)
        # Не даём set разрастаться бесконечно
        if len(_seen_media_groups) > 100:
            _seen_media_groups.clear()
            _seen_media_groups.add(mg_id)

    has_content = bool(
        message.text or message.photo or message.voice or
        message.video or message.video_note or message.audio or
        message.document or message.sticker
    )
    if not has_content:
        await message.answer("❌ Отправь текст, фото, голосовое или кружочек.")
        return

    if message.text and len(message.text) > 2000:
        await message.answer(f"❌ Слишком длинный текст ({len(message.text)} символов). Максимум — 2000.")
        return

    data = await state.get_data()
    category = data.get("category", "bug")
    await state.clear()

    user = message.from_user
    chat = message.chat
    icon, label = CATEGORIES[category]
    chat_info = f"{chat.title} ({chat.id})" if chat.title else f"лс ({chat.id})"
    user_info = f"@{user.username}" if user.username else user.first_name

    # Сохраняем в БД
    text_to_save = message.text or message.caption or None
    try:
        await feedback_repo.create_feedback(user.id, chat.id, user.username, category, text_to_save)
    except Exception:
        logger.exception("Не удалось сохранить фидбек в БД")

    # Уведомляем суперадмина
    if cfg.SUPERADMIN_ID and message.bot is not None:
        try:
            reply_kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(
                    text="✉️ Ответить",
                    callback_data=f"feedback:reply:{user.id}:{chat.id}",
                ),
            ]])
            await message.bot.send_message(
                cfg.SUPERADMIN_ID,
                f"{icon} <b>{label}</b>\n\n"
                f"Кто: {user_info} ({user.id})\n"
                f"Откуда: {chat_info}",
                parse_mode="HTML",
                reply_markup=reply_kb,
            )
            await message.forward(cfg.SUPERADMIN_ID)
        except Exception:
            logger.exception("Не удалось отправить фидбек суперадмину")

    await answer_menu(
        message,
        "✅ Спасибо! Сообщение отправлено разработчику.",
        reply_markup=kb_start(),
    )


# ── Ответ суперадмина пользователю ──────────────────────────────────

async def _allow_review(callback: CallbackQuery, access: AccessPolicy) -> bool:
    chat = callback.message.chat if accessible_message(callback.message) else None
    if access.can_review_feedback(callback.from_user.id, chat):
        return True
    await callback.answer()
    return False


@router.callback_query(F.data.startswith("feedback:reply:"))
async def cb_start_reply(callback: CallbackQuery, state: FSMContext, access: AccessPolicy) -> None:
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    if not await _allow_review(callback, access):
        return

    parts = callback.data.split(":")
    target_user_id = int(parts[2])
    target_chat_id = int(parts[3])

    await state.set_state(SuperadminReplyForm.waiting_text)
    await state.update_data(target_user_id=target_user_id, target_chat_id=target_chat_id)

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("✏️ Напиши ответ пользователю (или /cancel для отмены):")
    await callback.answer()


@router.message(SuperadminReplyForm.waiting_text, F.text)
async def process_superadmin_reply(message: Message, state: FSMContext, access: AccessPolicy) -> None:
    if (message.from_user is None or not access.can_review_feedback(message.from_user.id, message.chat)
            or message.bot is None):
        await state.clear()
        return

    data = await state.get_data()
    await state.clear()

    target_user_id = data["target_user_id"]
    target_chat_id = data["target_chat_id"]
    reply_text = f"💬 <b>Ответ разработчика:</b>\n\n{message.text}"

    # Пробуем отправить в лс
    try:
        await message.bot.send_message(target_user_id, reply_text, parse_mode="HTML")
        await message.answer("✅ Ответ отправлен пользователю в лс.")
        return
    except Exception:
        logger.debug("Не удалось отправить ответ в лс user_id=%s", target_user_id)

    # Если лс недоступно — пробуем в чат
    try:
        await message.bot.send_message(target_chat_id, reply_text, parse_mode="HTML")
        await message.answer("✅ Ответ отправлен в чат (лс недоступно).")
        return
    except Exception:
        logger.debug("Не удалось отправить ответ в чат chat_id=%s", target_chat_id)

    await message.answer("❌ Не удалось доставить ответ ни в лс, ни в чат.")


# ── Беклог (только суперадмин) ──────────────────────────────────────

async def _show_backlog(target: Message | CallbackQuery, page: int = 0) -> None:
    total = await feedback_repo.count_open_feedback()
    if total == 0:
        text = "✅ Беклог пуст — открытых обращений нет."
        if isinstance(target, CallbackQuery):
            if accessible_message(target.message):
                await target.message.edit_text(text)
        else:
            await target.answer(text)
        return

    items = await feedback_repo.get_open_feedback(limit=PAGE_SIZE, offset=page * PAGE_SIZE)
    kb = _backlog_kb(items, page, total)
    text = f"📋 <b>Беклог</b> — открытых: {total}"

    if isinstance(target, CallbackQuery):
        if accessible_message(target.message):
            await target.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
        await target.answer()
    else:
        await target.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("backlog"))
async def cmd_backlog(message: Message, access: AccessPolicy) -> None:
    if message.from_user is None:
        return
    if not access.is_superadmin(message.from_user.id):
        return
    if not access.can_review_feedback(message.from_user.id, message.chat):
        await message.answer("Список обращений доступен только в личном чате с ботом.")
        return
    await _show_backlog(message)


@router.callback_query(F.data.startswith("backlog:page:"))
async def cb_backlog_page(callback: CallbackQuery, access: AccessPolicy) -> None:
    if not callback.data:
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    if not await _allow_review(callback, access):
        return
    page = int(callback.data.split(":")[2])
    await _show_backlog(callback, page)


@router.callback_query(F.data.startswith("backlog:close:"))
async def cb_backlog_close(callback: CallbackQuery, access: AccessPolicy) -> None:
    if not callback.data:
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    if not await _allow_review(callback, access):
        return
    feedback_id = int(callback.data.split(":")[2])
    await feedback_repo.close_feedback(feedback_id)
    await callback.answer("✅ Закрыто")
    # Обновляем список с той же страницы
    await _show_backlog(callback, page=0)


@router.callback_query(F.data == "backlog:noop")
async def cb_backlog_noop(callback: CallbackQuery) -> None:
    await callback.answer()
