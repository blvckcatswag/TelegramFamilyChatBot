import logging

from aiogram import Router, F
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.types import Message, CallbackQuery

from app.services.access import AccessPolicy
from app.services.games.blackjack.service import BlackjackService, InvalidMove
from app.services.games.blackjack.views import cancellation_text
from app.db.repositories import blackjack as blackjack_repo
from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import chats as chats_repo
from app.db.repositories import duels as duels_repo
from app.db.repositories import home as home_repo
from app.db.repositories import reactions as reactions_repo
from app.db.repositories import reminders as reminders_repo
from app.db.repositories import roulette as roulette_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo
from app.bot.keyboards.inline import (
    main_menu_kb, games_menu_kb, reminders_menu_kb, weather_menu_kb,
    stats_menu_kb, settings_kb, back_to_menu_kb,
)

from app.utils.helpers import accessible_message, progress_bar, safe_edit_text, safe_edit_reply_markup
from app.bot.keyboards.reply import answer_menu, kb_start
from app.texts.core import BUTTON_UNAVAILABLE, WELCOME_TEXT, CANCEL_OK, CANCEL_NOTHING

logger = logging.getLogger(__name__)

router = Router()

HELP_TEXT = (
    "📖 <b>Список команд</b>\n\n"
    "<b>📌 Общие:</b>\n"
    "/start — Приветствие\n"
    "/menu — Главное меню\n"
    "/help — Этот список\n"
    "/status — Диагностика бота\n"
    "/mystats — Личная статистика\n"
    "/top — Таблица лидеров\n\n"
    "<b>🎮 Игры:</b>\n"
    "/cactus — Полить кактус\n"
    "/cat — Покормить кота\n"
    "/home — Порядок дома\n"
    "/duel @user [мин] — Вызвать на дуэль\n"
    "/roulette — Русская рулетка\n\n"
    "<b>📅 Напоминания и др.:</b>\n"
    "/remind — Создать напоминание\n"
    "/reminders — Мои напоминания\n"
    "/bot_svet — График отключений и выбор линии\n"
    "/weather — Погода сейчас\n"
    "/city_add город — Добавить город\n"
    "/city_del город — Удалить город\n"
    "/weather_time HH:MM — Время рассылки (OWNER)\n"
    "/birthday_add имя дд.мм — Добавить ДР (OWNER)\n"
    "/birthdays — Список дней рождения\n"
    "/ясно_топ — Топ «ясно»\n"
    "/top_reactions — Топ реакций\n"
    "/my_reactions — Мои реакции\n"
    "/awards — Награды за прошлый месяц\n"
    "/awards_preview — Итоги в личку (для администраторов)\n"
    "/awards_all — Все награды"
)


@router.message(F.migrate_to_chat_id)
async def on_migrate_to_chat_id(message: Message) -> None:
    """Handle group -> supergroup migration service message sent by Telegram."""
    old_chat_id = message.chat.id
    new_chat_id = message.migrate_to_chat_id
    if new_chat_id is None:
        return
    logger.info("Received migrate_to_chat_id: %s -> %s", old_chat_id, new_chat_id)
    try:
        await chats_repo.migrate_chat(old_chat_id, new_chat_id)
        logger.info("Chat migration complete: %s -> %s", old_chat_id, new_chat_id)
    except Exception:
        logger.exception("Failed to migrate chat %s -> %s", old_chat_id, new_chat_id)


@router.message(Command("cancel"), ~StateFilter(default_state))
async def cmd_cancel(message: Message, state: FSMContext):
    await state.clear()
    await answer_menu(message, CANCEL_OK, reply_markup=kb_start(), parse_mode="HTML")


@router.message(Command("cancel"), StateFilter(default_state))
async def cmd_cancel_idle(message: Message, blackjack: BlackjackService | None = None):
    if blackjack and message.from_user and not message.sender_chat:
        key = message.chat.id, message.from_user.id
        if key in blackjack.sessions:
            try:
                amount = await blackjack.cancel(key)
            except InvalidMove as error:
                return await message.answer(str(error))
            return await message.answer(cancellation_text(amount))
    await answer_menu(message, CANCEL_NOTHING, reply_markup=kb_start(), parse_mode="HTML")


@router.message(Command("start"))
async def cmd_start(message: Message):
    if message.chat.type == "private" and message.from_user:
        from app.db.repositories.electricity import started
        await started(message.from_user.id)
    await answer_menu(message, WELCOME_TEXT, reply_markup=kb_start(), parse_mode="HTML")


@router.message(Command("menu"))
async def cmd_menu(message: Message):
    await message.answer(
        "🏠 <b>Главное меню</b>\nВыбери раздел:",
        reply_markup=main_menu_kb(), parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message):
    await message.answer(HELP_TEXT, reply_markup=back_to_menu_kb(), parse_mode="HTML")


@router.message(Command("status"))
async def cmd_status(message: Message):
    chat_id = message.chat.id
    settings = await settings_repo.get_settings(chat_id)
    cities = await weather_repo.get_weather_cities(chat_id)
    reminders = await reminders_repo.get_active_reminders(chat_id)
    home = await home_repo.get_home_order(chat_id)

    modules = []
    for key, label in [
        ("weather_enabled", "⛅ Погода"),
        ("games_enabled", "🎮 Игры"),
        ("translator_enabled", "🔎 Переводчик"),
        ("birthdays_enabled", "🎂 Дни рождения"),
    ]:
        state = "✅" if settings.get(key) else "❌"
        modules.append(f"  {state} {label}")

    modules_text = "\n".join(modules)
    cities_text = ", ".join(cities) if cities else "не добавлены"
    weather_time = settings.get("weather_time", "08:00")
    text = (
        "📊 <b>Статус бота</b>\n\n"
        f"<b>Модули:</b>\n{modules_text}\n\n"
        f"🌡️ Время погоды: {weather_time}\n"
        f"🏙️ Города: {cities_text}\n"
        f"🔔 Напоминаний: {len(reminders)}\n"
        f"🏠 Порядок дома: {progress_bar(home)}"
    )
    await message.answer(text, parse_mode="HTML")


@router.message(Command("mystats"))
async def cmd_mystats(message: Message):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id

    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    cat = await cat_repo.get_cat(chat_id, user_id)
    duel_stats = await duels_repo.get_duel_stats(chat_id, user_id)
    roulette_survived = await roulette_repo.get_roulette_survival_count(chat_id, user_id)
    reactions_received = await reactions_repo.get_my_reactions_count(chat_id, user_id)
    bj = await blackjack_repo.get_blackjack_profile(chat_id, user_id)

    text = (
        f"👤 <b>Статистика {message.from_user.first_name}</b>\n\n"
        f"🌵 Кактус: {cactus.height_cm} см ({cactus.total_plays} поливов)\n"
        f"🐈 Кот: {cat.mood_score} очков ({cat.total_plays} кормлений)\n"
        f"⚔️ Дуэли: {duel_stats.wins}/{duel_stats.total} побед\n"
        f"🔫 Рулетка: выжил {roulette_survived} раз\n"
        f"👍 Реакций получено: {reactions_received}\n"
        f"💰 Кредиты: {bj['balance']} (макс: {bj['max_balance']})"
    )
    await message.answer(text, reply_markup=back_to_menu_kb(), parse_mode="HTML")


@router.message(Command("top"))
async def cmd_top(message: Message):
    chat_id = message.chat.id

    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return "  Пока никого"
        lines = []
        for i, item in enumerate(items, 1):
            name = item.get("first_name") or item.get("username") or "?"
            lines.append(f"  {i}. {name} — {item[val_key]} {unit}")
        return "\n".join(lines)

    text = (
        "🏆 <b>Таблица лидеров</b>\n\n"
        f"<b>🌵 Кактус:</b>\n{fmt_list(cactus_top, 'height_cm', 'см')}\n\n"
        f"<b>🐈 Кот:</b>\n{fmt_list(cat_top, 'mood_score', 'очков')}\n\n"
        f"<b>⚔️ Дуэли:</b>\n{fmt_list(duel_top, 'wins', 'побед')}"
    )
    await message.answer(text, reply_markup=back_to_menu_kb(), parse_mode="HTML")


# ──────────────────── Menu navigation callbacks ────────────────────

@router.callback_query(F.data == "menu:main")
async def cb_menu_main(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, 
        "🏠 <b>Главное меню</b>\nВыбери раздел:",
        reply_markup=main_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:games")
async def cb_menu_games(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, 
        "🎮 <b>Игры</b>\nВыбери игру:",
        reply_markup=games_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:reminders")
async def cb_menu_reminders(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, 
        "📅 <b>Напоминания</b>",
        reply_markup=reminders_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:weather")
async def cb_menu_weather(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, 
        "⛅ <b>Погода</b>",
        reply_markup=weather_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:stats")
async def cb_menu_stats(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, 
        "📊 <b>Статистика</b>",
        reply_markup=stats_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:help")
async def cb_menu_help(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    await safe_edit_text(callback.message, HELP_TEXT, reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "menu:settings")
async def cb_menu_settings(callback: CallbackQuery, access: AccessPolicy):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    if not await access.can_manage_chat(user_id, chat_id):
        await callback.answer("⛔ Только для OWNER", show_alert=True)
        return

    settings = await settings_repo.get_settings(chat_id)
    await safe_edit_text(callback.message, 
        "⚙️ <b>Настройки</b>\nНажми для переключения:",
        reply_markup=settings_kb(settings), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("setting:"))
async def cb_toggle_setting(callback: CallbackQuery, access: AccessPolicy):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    if not await access.can_manage_chat(user_id, chat_id):
        await callback.answer("⛔ Только для OWNER", show_alert=True)
        return

    key = callback.data.removeprefix("setting:")
    if key not in settings_repo.TOGGLES:
        await callback.answer("Неизвестная настройка.", show_alert=True)
        return
    settings = await settings_repo.get_settings(chat_id)
    new_val = not bool(settings.get(key))
    await settings_repo.update_setting(chat_id, key, new_val)

    settings = await settings_repo.get_settings(chat_id)
    await safe_edit_reply_markup(callback.message, reply_markup=settings_kb(settings))
    await callback.answer("✅ Изменено")


@router.callback_query(F.data == "stats:my")
async def cb_stats_my(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    cat = await cat_repo.get_cat(chat_id, user_id)
    duel_stats = await duels_repo.get_duel_stats(chat_id, user_id)
    roulette_survived = await roulette_repo.get_roulette_survival_count(chat_id, user_id)
    reactions_received = await reactions_repo.get_my_reactions_count(chat_id, user_id)

    text = (
        f"👤 <b>Статистика {callback.from_user.first_name}</b>\n\n"
        f"🌵 Кактус: {cactus.height_cm} см ({cactus.total_plays} поливов)\n"
        f"🐈 Кот: {cat.mood_score} очков ({cat.total_plays} кормлений)\n"
        f"⚔️ Дуэли: {duel_stats.wins}/{duel_stats.total} побед\n"
        f"🔫 Рулетка: выжил {roulette_survived} раз\n"
        f"👍 Реакций: {reactions_received}"
    )
    await safe_edit_text(callback.message, text, reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "stats:top")
async def cb_stats_top(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(BUTTON_UNAVAILABLE)
        return
    chat_id = callback.message.chat.id

    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return "  Пока никого"
        lines = []
        for i, item in enumerate(items, 1):
            name = item.get("first_name") or item.get("username") or "?"
            lines.append(f"  {i}. {name} — {item[val_key]} {unit}")
        return "\n".join(lines)

    text = (
        "🏆 <b>Таблица лидеров</b>\n\n"
        f"<b>🌵 Кактус:</b>\n{fmt_list(cactus_top, 'height_cm', 'см')}\n\n"
        f"<b>🐈 Кот:</b>\n{fmt_list(cat_top, 'mood_score', 'очков')}\n\n"
        f"<b>⚔️ Дуэли:</b>\n{fmt_list(duel_top, 'wins', 'побед')}"
    )
    await safe_edit_text(callback.message, text, reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()
