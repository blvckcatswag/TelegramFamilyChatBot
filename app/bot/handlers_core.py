import logging

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import default_state
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
    ReplyParameters,
)

from app.bot.keyboards.inline import (
    back_to_menu_kb,
    games_menu_kb,
    main_menu_kb,
    reminders_menu_kb,
    settings_kb,
    stats_menu_kb,
    weather_menu_kb,
)
from app.bot.keyboards.reply import answer_menu, group_menu_hint, kb_start
from app.db.repositories import blackjack as blackjack_repo
from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import chats as chats_repo
from app.db.repositories import duels as duels_repo
from app.db.repositories import home as home_repo
from app.db.repositories import locales
from app.db.repositories import reactions as reactions_repo
from app.db.repositories import reminders as reminders_repo
from app.db.repositories import roulette as roulette_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo
from app.i18n import group_language, help_text, language, personal, shared, tr
from app.services.access import AccessPolicy
from app.services.games.blackjack.service import BlackjackService, InvalidMove
from app.services.games.blackjack.views import cancellation_text
from app.utils.helpers import (
    accessible_message,
    progress_bar,
    safe_edit_reply_markup,
    safe_edit_text,
)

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
    await answer_menu(message, tr("core.cancel"), reply_markup=kb_start(), parse_mode="HTML")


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
    await answer_menu(message, tr("core.idle"), reply_markup=kb_start(), parse_mode="HTML")


@router.message(Command("start"))
async def cmd_start(message: Message):
    if message.chat.type == "private" and message.from_user:
        from app.db.repositories.electricity import started
        await started(message.from_user.id)
    await answer_menu(message, group_menu_hint(message, tr("core.welcome")), reply_markup=kb_start())


@router.message(Command("menu"))
@group_language()
async def cmd_menu(message: Message):
    await message.answer(
        tr("core.cmd_menu"),
        reply_markup=main_menu_kb(), parse_mode="HTML",
    )


@router.message(Command("help"))
@group_language()
async def cmd_help(message: Message):
    await message.answer(help_text(HELP_TEXT), reply_markup=back_to_menu_kb(), parse_mode="HTML")


@router.message(Command("status"))
async def cmd_status(message: Message):
    chat_id = message.chat.id
    settings = await settings_repo.get_settings(chat_id)
    cities = await weather_repo.get_weather_cities(chat_id)
    reminders = await reminders_repo.get_active_reminders(chat_id)
    home = await home_repo.get_home_order(chat_id)

    modules = []
    for key, label in [
        ("weather_enabled", tr("core.cmd_status")),
        ("games_enabled", tr("core.cmd_status_2")),
        ("translator_enabled", tr("core.cmd_status_3")),
        ("birthdays_enabled", tr("core.cmd_status_4")),
    ]:
        state = "✅" if settings.get(key) else "❌"
        modules.append(f"  {state} {label}")

    modules_text = "\n".join(modules)
    cities_text = ", ".join(cities) if cities else tr("core.cmd_status_5")
    weather_time = settings.get("weather_time", "08:00")
    text = (
        tr(
            "core.cmd_status_6",
            modules_text=modules_text,
            weather_time=weather_time,
            cities_text=cities_text,
            reminder_count=len(reminders),
            order_bar=progress_bar(home),
        )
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
        tr(
            "core.cmd_mystats",
            display_name=message.from_user.first_name,
            height_cm=cactus.height_cm,
            waterings=cactus.total_plays,
            mood=cat.mood_score,
            feedings=cat.total_plays,
            duel_wins=duel_stats.wins,
            duel_total=duel_stats.total,
            roulette_survived=roulette_survived,
            reactions_received=reactions_received,
            balance=bj['balance'],
            max_balance=bj['max_balance'],
        )
    )
    await message.answer(text, reply_markup=back_to_menu_kb(), parse_mode="HTML")


@router.message(Command("top"))
@group_language()
async def cmd_top(message: Message):
    chat_id = message.chat.id

    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return tr("core.fmt_list")
        lines = []
        for i, item in enumerate(items, 1):
            name = item.get("first_name") or item.get("username") or "?"
            lines.append(f"  {i}. {name} — {item[val_key]} {unit}")
        return "\n".join(lines)

    text = (
        tr(
            "core.cmd_top",
            cactus_ranking=fmt_list(cactus_top, 'height_cm', 'см'),
            cat_ranking=fmt_list(cat_top, 'mood_score', tr("core.points")),
            duel_ranking=fmt_list(duel_top, 'wins', tr("core.wins")),
        )
    )
    await message.answer(text, reply_markup=back_to_menu_kb(), parse_mode="HTML")


# ──────────────────── Menu navigation callbacks ────────────────────

@router.callback_query(F.data == "menu:main")
@group_language()
async def cb_menu_main(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, 
        tr("core.cmd_menu"),
        reply_markup=main_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:games")
@group_language()
async def cb_menu_games(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, 
        tr("core.cb_menu_games"),
        reply_markup=games_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:reminders")
@group_language()
async def cb_menu_reminders(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, 
        tr("core.cb_menu_reminders"),
        reply_markup=reminders_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:weather")
@group_language()
async def cb_menu_weather(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, 
        tr("core.cb_menu_weather"),
        reply_markup=weather_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:stats")
@group_language()
async def cb_menu_stats(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, 
        tr("core.cb_menu_stats"),
        reply_markup=stats_menu_kb(), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "menu:help")
@group_language()
async def cb_menu_help(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    await safe_edit_text(callback.message, help_text(HELP_TEXT), reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "menu:settings")
@group_language()
async def cb_menu_settings(callback: CallbackQuery, access: AccessPolicy):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    with language(personal.get()):
        await show_language(callback.message, callback.from_user.id)
    if not await access.can_manage_chat(user_id, chat_id):
        await callback.answer()
        return

    settings = await settings_repo.get_settings(chat_id)
    await safe_edit_text(callback.message, 
        tr("core.cb_menu_settings_2"),
        reply_markup=settings_kb(settings, owner=await access.owns_group(user_id, chat_id)), parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("setting:"))
@group_language()
async def cb_toggle_setting(callback: CallbackQuery, access: AccessPolicy):
    if not callback.data or not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    if not await access.can_manage_chat(user_id, chat_id):
        await callback.answer(tr("core.cb_menu_settings", locale=personal.get()), show_alert=True)
        return

    key = callback.data.removeprefix("setting:")
    if key not in settings_repo.TOGGLES:
        await callback.answer(tr("core.cb_toggle_setting", locale=personal.get()), show_alert=True)
        return
    settings = await settings_repo.get_settings(chat_id)
    new_val = not bool(settings.get(key))
    await settings_repo.update_setting(chat_id, key, new_val)

    settings = await settings_repo.get_settings(chat_id)
    await safe_edit_reply_markup(callback.message, reply_markup=settings_kb(settings, owner=await access.owns_group(user_id, chat_id)))
    await callback.answer(tr("core.cb_toggle_setting_2", locale=personal.get()))


@router.callback_query(F.data == "stats:my")
@group_language()
async def cb_stats_my(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat_id = callback.message.chat.id
    user_id = callback.from_user.id

    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    cat = await cat_repo.get_cat(chat_id, user_id)
    duel_stats = await duels_repo.get_duel_stats(chat_id, user_id)
    roulette_survived = await roulette_repo.get_roulette_survival_count(chat_id, user_id)
    reactions_received = await reactions_repo.get_my_reactions_count(chat_id, user_id)

    text = (
        tr(
            "core.cb_stats_my",
            display_name=callback.from_user.first_name,
            height_cm=cactus.height_cm,
            waterings=cactus.total_plays,
            mood=cat.mood_score,
            feedings=cat.total_plays,
            duel_wins=duel_stats.wins,
            duel_total=duel_stats.total,
            roulette_survived=roulette_survived,
            reactions_received=reactions_received,
        )
    )
    await safe_edit_text(callback.message, text, reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "stats:top")
@group_language()
async def cb_stats_top(callback: CallbackQuery):
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable", locale=personal.get()))
        return
    chat_id = callback.message.chat.id

    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return tr("core.fmt_list")
        lines = []
        for i, item in enumerate(items, 1):
            name = item.get("first_name") or item.get("username") or "?"
            lines.append(f"  {i}. {name} — {item[val_key]} {unit}")
        return "\n".join(lines)

    text = (
        tr(
            "core.cmd_top",
            cactus_ranking=fmt_list(cactus_top, 'height_cm', 'см'),
            cat_ranking=fmt_list(cat_top, 'mood_score', tr("core.points")),
            duel_ranking=fmt_list(duel_top, 'wins', tr("core.wins")),
        )
    )
    await safe_edit_text(callback.message, text, reply_markup=back_to_menu_kb(), parse_mode="HTML")
    await callback.answer()

@router.message(Command("language"))
async def cmd_language(message: Message) -> None:
    if message.from_user:
        await show_language(message, message.from_user.id)


def language_menu(mode: str, locale: str, author: int | None = None) -> tuple[str, InlineKeyboardMarkup]:
    names = {"uk": "🇺🇦 Українська", "ru": "🇷🇺 Русский", "auto": "📱 " + tr("language.auto")}
    title = names[locale] if mode != "auto" else f"{names['auto']} ({names[locale]})"
    text = f"{tr('language.personal')} · {title}"
    if author is not None:
        group = shared.get()
        settings = tr("inline.main_menu_kb_7", locale=group)
        hint = tr("language.group_hint", settings=settings)
        text += f"\n{tr('language.group')} · {names[group]}\n\n{hint}\n\n💡 {tr('menu.group_hint')}"
    suffix = f":{author}" if author is not None else ""
    rows = [
        [InlineKeyboardButton(text=("✅ " if value == mode else "") + label,
                              callback_data=f"language:{value}{suffix}")]
        for value, label in names.items()
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def show_language(message: Message, user_id: int) -> None:
    author = user_id if message.chat.id < 0 else None
    text, markup = language_menu(await locales.preference(user_id), personal.get(), author)
    await message.answer(
        text, reply_parameters=ReplyParameters(message_id=message.message_id), reply_markup=markup,
    )


@router.callback_query(F.data.regexp(r"^language:(uk|ru|auto)(:[0-9]{1,20})?$"))
async def choose_language(callback: CallbackQuery) -> None:
    user = callback.from_user
    _, mode, *author = (callback.data or "").split(":")
    await locales.set_personal(user.id, mode)
    locale = await locales.user_locale(user.id, user.language_code)
    await callback.answer(tr("core.cb_toggle_setting_2", locale=locale))
    if accessible_message(callback.message):
        source = callback.message.reply_to_message
        with language(locale):
            title = tr("core.cmd_menu")
            private = callback.message.chat.type == "private"
            own_source = source and source.from_user and source.from_user.id == user.id
            # Меню настроек может быть ответом на сообщение самого бота.
            # Проверяем автора по исходной разметке даже при подмене callback_data.
            buttons = callback.message.reply_markup
            own_card = (
                author == [str(user.id)] and buttons
                and any(b.callback_data == callback.data for row in buttons.inline_keyboard for b in row)
            )
            if private or own_card or (not author and own_source):
                text, markup = language_menu(mode, locale, None if private else user.id)
                await safe_edit_text(callback.message, text, reply_markup=markup)
            if private:
                await answer_menu(callback.message, title, reply_markup=kb_start())
            elif own_source and source:
                await answer_menu(source, title, reply_markup=kb_start())
            else:
                await callback.message.answer(
                    f'<a href="tg://user?id={user.id}">🌐</a> {title}', parse_mode="HTML",
                    reply_markup=kb_start().model_copy(update={"selective": True}),
                )


@router.callback_query(F.data.in_({"group_language:uk", "group_language:ru"}))
async def choose_group_language(callback: CallbackQuery) -> None:
    if not accessible_message(callback.message):
        await callback.answer(tr("core.unavailable"))
        return
    chat_id = callback.message.chat.id
    locale = (callback.data or "").partition(":")[2]
    if not await locales.set_group(chat_id, callback.from_user.id, locale):
        await callback.answer(tr("language.owner"), show_alert=True)
        return
    await callback.answer(tr("core.cb_toggle_setting_2"))
    with language(locale):
        await safe_edit_text(callback.message, tr("core.cb_menu_settings_2"),
                             reply_markup=settings_kb(await settings_repo.get_settings(chat_id), owner=True), parse_mode="HTML")
