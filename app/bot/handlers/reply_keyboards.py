import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Router, F, Bot
from aiogram.fsm.context import FSMContext
from aiogram.types import Message


class _DeleteTriggerMiddleware(BaseMiddleware):
    """Удаляет сообщение с кнопкой после обработки и сбрасывает активный FSM-флоу.

    Сброс состояния нужен чтобы нажатие любой кнопки навигации прерывало
    текущий ввод (напоминание, фидбек, донат, дни рождения и тд).
    """

    async def __call__(
        self,
        handler: Callable[[Message, dict[str, Any]], Awaitable[Any]],
        event: Message,
        data: dict[str, Any],
    ) -> Any:
        state: FSMContext = data.get("state")
        if state and await state.get_state() is not None:
            await state.clear()

        result = await handler(event, data)
        try:
            await event.delete()
        except Exception:
            pass
        return result

from app.services.access import AccessPolicy
from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import duels as duels_repo
from app.db.repositories import quotes as quotes_repo
from app.db.repositories import reactions as reactions_repo
from app.db.repositories import roulette as roulette_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo
from app.texts.help import HELP_FULL, HELP_GAMES
from app.bot.keyboards import labels
from app.bot.keyboards.inline import settings_kb, weather_cities_delete_kb
from app.services.reminders.service import ReminderService
from app.services.games.roulette.service import RouletteService

from app.services.games.blackjack.handlers import cmd_blackjack
from app.services.games.blackjack.service import BlackjackService
from app.services.games.cactus import play_cactus
from app.services.games.cat import _send_cat
from app.services.games.home import cmd_home, _do_home_action
from app.services.games.roulette.handlers import cmd_roulette
from app.services.reminders.handler import cmd_remind, cmd_reminders
from app.services.weather.handler import get_weather_for_chat, WeatherAddCity
from app.services.awards.handler import cmd_awards
from app.services.feedback.handler import cmd_feedback
from app.services.donate.handler import cmd_donate
from app.bot.keyboards.reply import (
    kb_start, kb_menu, kb_games, kb_cat, kb_home, kb_reminders,
    kb_weather, kb_quotes, kb_stats, kb_help,
)

router = Router()
router.message.middleware(_DeleteTriggerMiddleware())
logger = logging.getLogger(__name__)

# ── Navigation ──────────────────────────────────────────────────────


@router.message(F.text == labels.MENU)
async def handle_menu(message: Message):
    logger.info("Reply KB: 📋 Меню — user=%s", message.from_user.id)
    await message.answer(
        "📋 <b>Главное меню</b>\n\nВыбери раздел:",
        reply_markup=kb_menu(), parse_mode="HTML",
    )


@router.message(F.text == labels.BACK_TO_START)
async def handle_back_to_start(message: Message):
    logger.info("Reply KB: ◀️ На главную — user=%s", message.from_user.id)
    await message.answer(
        "🤖 <b>Главный экран</b>\n\nВыбери что делать:",
        reply_markup=kb_start(), parse_mode="HTML",
    )


@router.message(F.text == labels.BACK_TO_MENU)
async def handle_back_to_menu(message: Message):
    logger.info("Reply KB: ◀️ Назад — user=%s", message.from_user.id)
    await message.answer(
        "📋 <b>Главное меню</b>\n\nВыбери раздел:",
        reply_markup=kb_menu(), parse_mode="HTML",
    )


# ── Level 1 → Level 2 navigation ───────────────────────────────────


@router.message(F.text == labels.GAMES)
async def handle_games(message: Message):
    logger.info("Reply KB: 🎮 Игры — user=%s", message.from_user.id)
    await message.answer(
        "🎮 <b>Игры</b>\n\nВыбери игру:",
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text == labels.REMINDERS_MENU)
async def handle_reminders_menu(message: Message):
    logger.info("Reply KB: 📅 Напоминания — user=%s", message.from_user.id)
    await message.answer(
        "📅 <b>Напоминания</b>\n\nУправление напоминаниями:",
        reply_markup=kb_reminders(), parse_mode="HTML",
    )


@router.message(F.text == labels.WEATHER_MENU)
async def handle_weather_menu(message: Message):
    logger.info("Reply KB: 🌤️ Погода — user=%s", message.from_user.id)
    await message.answer(
        "🌤️ <b>Погода</b>\n\nУправление погодой:",
        reply_markup=kb_weather(), parse_mode="HTML",
    )


@router.message(F.text == labels.QUOTES_MENU)
async def handle_quotes_menu(message: Message):
    logger.info("Reply KB: 💬 Цитаты — user=%s", message.from_user.id)
    await message.answer(
        "💬 <b>Цитатник</b>\n\nВыбери раздел:",
        reply_markup=kb_quotes(), parse_mode="HTML",
    )


@router.message(F.text == labels.STATS_MENU)
async def handle_stats_menu(message: Message):
    logger.info("Reply KB: 📊 Статистика — user=%s", message.from_user.id)
    await message.answer(
        "📊 <b>Статистика</b>\n\nВыбери что смотреть:",
        reply_markup=kb_stats(), parse_mode="HTML",
    )


@router.message(F.text == labels.HELP_MENU)
async def handle_help_menu(message: Message):
    logger.info("Reply KB: ℹ️ Справка — user=%s", message.from_user.id)
    await message.answer(
        "ℹ️ <b>Справка</b>\n\nВыбери раздел:",
        reply_markup=kb_help(), parse_mode="HTML",
    )


@router.message(F.text == labels.FEEDBACK)
async def handle_feedback(message: Message, state: FSMContext):
    logger.info("Reply KB: 📣 Фидбек — user=%s", message.from_user.id)
    await cmd_feedback(message, state)


@router.message(F.text == labels.DONATE)
async def handle_donate(message: Message):
    logger.info("Reply KB: 💝 Поддержать — user=%s", message.from_user.id)
    await cmd_donate(message)


@router.message(F.text == labels.SETTINGS)
async def handle_settings(message: Message, access: AccessPolicy):
    logger.info("Reply KB: ⚙️ Настройки — user=%s", message.from_user.id)
    chat_id = message.chat.id
    user_id = message.from_user.id
    if not await access.can_manage_chat(user_id, chat_id):
        await message.answer(
            "❌ Настройки доступны только владельцу чата.",
            reply_markup=kb_menu(),
        )
        return
    settings = await settings_repo.get_settings(chat_id)
    await message.answer(
        "⚙️ <b>Настройки чата</b>\n\nНажми кнопку для переключения модуля:",
        reply_markup=settings_kb(settings), parse_mode="HTML",
    )


# ── Games ───────────────────────────────────────────────────────────


@router.message(F.text == labels.CACTUS)
async def handle_cactus(message: Message, bot: Bot):
    logger.info("Reply KB: 🌵 Полить кактус — user=%s", message.from_user.id)
    await play_cactus(message, bot)


@router.message(F.text == labels.CAT)
async def handle_cat(message: Message):
    logger.info("Reply KB: 🐈 Кот — user=%s", message.from_user.id)
    await message.answer(
        "🐈 <b>Кот</b>\n\nЧто сделать с котом?",
        reply_markup=kb_cat(), parse_mode="HTML",
    )


@router.message(F.text == labels.CAT_FEED)
async def handle_cat_feed(message: Message, bot: Bot):
    logger.info("Reply KB: 🍗 Покормить — user=%s", message.from_user.id)
    await _send_cat(message, bot, message.from_user.id, "feed")


@router.message(F.text == labels.CAT_PET)
async def handle_cat_pet(message: Message, bot: Bot):
    logger.info("Reply KB: 🐾 Погладить — user=%s", message.from_user.id)
    await _send_cat(message, bot, message.from_user.id, "pet")


@router.message(F.text == labels.CAT_PLAY)
async def handle_cat_play(message: Message, bot: Bot):
    logger.info("Reply KB: 🧶 Поиграть — user=%s", message.from_user.id)
    await _send_cat(message, bot, message.from_user.id, "play")


@router.message(F.text == labels.BACK_TO_GAMES)
async def handle_back_to_games(message: Message):
    logger.info("Reply KB: ◀️ К играм — user=%s", message.from_user.id)
    await message.answer(
        "🎮 <b>Игры</b>\n\nВыбери игру:",
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text == labels.DUEL)
async def handle_duel(message: Message):
    logger.info("Reply KB: ⚔️ Дуэль — user=%s", message.from_user.id)
    await message.answer(
        "⚔️ <b>Дуэль</b>\n\n"
        "Чтобы вызвать кого-то на дуэль, напиши команду:\n"
        "<code>/duel @username [минуты]</code>\n\n"
        "Пример: <code>/duel @Masha 5</code>",
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text == labels.ROULETTE)
async def handle_roulette(message: Message, roulette: RouletteService):
    logger.info("Reply KB: 🔫 Рулетка — user=%s", message.from_user.id)
    await cmd_roulette(message, roulette)


@router.message(F.text == labels.BLACKJACK)
async def handle_blackjack(message: Message, blackjack: BlackjackService):
    logger.info("Reply KB: 🃏 Блэкджек — user=%s", message.from_user.id)
    await cmd_blackjack(message, blackjack)


@router.message(F.text == labels.HOME)
async def handle_home(message: Message):
    logger.info("Reply KB: 🧹 Порядок — user=%s", message.from_user.id)
    await message.answer(
        "🧹 <b>Порядок дома</b>\n\nЧто будем делать?",
        reply_markup=kb_home(), parse_mode="HTML",
    )
    await cmd_home(message)


@router.message(F.text.in_(set(labels.HOME_BY_LABEL)))
async def handle_home_action(message: Message):
    await _do_home_action(message, labels.HOME_BY_LABEL[message.text])


@router.message(F.text == labels.TOP_GAMES)
async def handle_top_games(message: Message):
    logger.info("Reply KB: 🏆 Топ — user=%s", message.from_user.id)
    chat_id = message.chat.id
    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return "  Пока никого"
        return "\n".join(
            f"  {i}. {it.get('first_name') or it.get('username') or '?'} — {it[val_key]} {unit}"
            for i, it in enumerate(items, 1)
        )

    text = (
        "🏆 <b>Таблица лидеров</b>\n\n"
        f"<b>🌵 Кактус:</b>\n{fmt_list(cactus_top, 'height_cm', 'см')}\n\n"
        f"<b>🐈 Кот:</b>\n{fmt_list(cat_top, 'mood_score', 'очков')}\n\n"
        f"<b>⚔️ Дуэли:</b>\n{fmt_list(duel_top, 'wins', 'побед')}"
    )
    await message.answer(text, reply_markup=kb_games(), parse_mode="HTML")


# ── Reminders ───────────────────────────────────────────────────────


@router.message(F.text == labels.CREATE_REMINDER)
async def handle_create_reminder(message: Message, state: FSMContext):
    logger.info("Reply KB: ➕ Создать напоминание — user=%s", message.from_user.id)
    await cmd_remind(message, state)


@router.message(F.text == labels.MY_REMINDERS)
async def handle_my_reminders(message: Message, reminder_service: ReminderService):
    logger.info("Reply KB: 📋 Мои напоминания — user=%s", message.from_user.id)
    await cmd_reminders(message, reminder_service)


# ── Weather ─────────────────────────────────────────────────────────


@router.message(F.text == labels.WEATHER_NOW)
async def handle_weather_now(message: Message):
    logger.info("Reply KB: 🌡️ Текущая погода — user=%s", message.from_user.id)
    text = await get_weather_for_chat(message.chat.id)
    await message.answer(text, reply_markup=kb_weather(), parse_mode="HTML")


@router.message(F.text == labels.ADD_CITY)
async def handle_add_city(message: Message, state: FSMContext):
    logger.info("Reply KB: ➕ Добавить город — user=%s", message.from_user.id)
    await state.set_state(WeatherAddCity.waiting_city)
    await message.answer("🏙️ Напиши название города:")


@router.message(F.text == labels.DEL_CITY)
async def handle_del_city(message: Message):
    logger.info("Reply KB: ➖ Удалить город — user=%s", message.from_user.id)
    cities = await weather_repo.get_weather_cities(message.chat.id)
    if not cities:
        await message.answer("Нет добавленных городов.", reply_markup=kb_weather())
        return
    await message.answer(
        "🏙️ Выбери город для удаления:",
        reply_markup=weather_cities_delete_kb(cities),
    )


# ── Quotes ──────────────────────────────────────────────────────────

_MEDIA_LABELS = {
    "photo": "[Фото]",
    "voice": "[Голосовое]",
    "video_note": "[Кружочек]",
    "video": "[Видео]",
    "sticker": "[Стикер]",
    "audio": "[Аудио]",
    "document": "[Документ]",
}


@router.message(F.text.in_(set(labels.QUOTE_CATEGORIES.keys())))
async def handle_quote_category(message: Message):
    logger.info("Reply KB: quote category '%s' — user=%s", message.text, message.from_user.id)
    category = labels.QUOTE_CATEGORIES[message.text]
    quote = await quotes_repo.get_random_quote(message.chat.id, category=category)
    if not quote:
        await message.answer(f"💬 Нет цитат в разделе «{message.text}».", reply_markup=kb_quotes())
        return
    text = quote.get("text")
    media_type = quote.get("media_type")
    if not text and media_type:
        text = _MEDIA_LABELS.get(media_type, "[Медиа]")
    elif not text:
        text = "..."
    author = quote.get("first_name") or quote.get("username") or "Неизвестный"
    await message.answer(
        f"💬 <i>«{text}»</i>\n— {author}",
        reply_markup=kb_quotes(), parse_mode="HTML",
    )


@router.message(F.text == labels.QUOTE_TOP_AUTHORS)
async def handle_quote_top_authors(message: Message):
    logger.info("Reply KB: 📊 Топ авторов — user=%s", message.from_user.id)
    counts = await quotes_repo.get_quote_counts(message.chat.id)
    if not counts:
        await message.answer("💬 Нет сохранённых цитат.", reply_markup=kb_quotes())
        return
    lines = ["📊 <b>Топ авторов цитат</b>\n"]
    for i, c in enumerate(counts, 1):
        name = c.get("first_name") or c.get("username") or "?"
        lines.append(f"{i}. {name} — {c['cnt']} цитат")
    await message.answer("\n".join(lines), reply_markup=kb_quotes(), parse_mode="HTML")


# ── Stats ───────────────────────────────────────────────────────────


@router.message(F.text == labels.MY_PROFILE)
async def handle_my_profile(message: Message):
    logger.info("Reply KB: 👤 Мой профиль — user=%s", message.from_user.id)
    chat_id = message.chat.id
    user_id = message.from_user.id
    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    cat = await cat_repo.get_cat(chat_id, user_id)
    duel_stats = await duels_repo.get_duel_stats(chat_id, user_id)
    roulette_survived = await roulette_repo.get_roulette_survival_count(chat_id, user_id)
    reactions_received = await reactions_repo.get_my_reactions_count(chat_id, user_id)
    text = (
        f"👤 <b>Статистика {message.from_user.first_name}</b>\n\n"
        f"🌵 Кактус: {cactus['height_cm']} см ({cactus['total_plays']} поливов)\n"
        f"🐈 Кот: {cat['mood_score']} очков ({cat['total_plays']} кормлений)\n"
        f"⚔️ Дуэли: {duel_stats['wins']}/{duel_stats['total']} побед\n"
        f"🔫 Рулетка: выжил {roulette_survived} раз\n"
        f"👍 Реакций получено: {reactions_received}"
    )
    await message.answer(text, reply_markup=kb_stats(), parse_mode="HTML")


@router.message(F.text == labels.LEADERBOARD)
async def handle_leaderboard(message: Message):
    logger.info("Reply KB: 🏆 Таблица лидеров — user=%s", message.from_user.id)
    chat_id = message.chat.id
    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return "  Пока никого"
        return "\n".join(
            f"  {i}. {it.get('first_name') or it.get('username') or '?'} — {it[val_key]} {unit}"
            for i, it in enumerate(items, 1)
        )

    text = (
        "🏆 <b>Таблица лидеров</b>\n\n"
        f"<b>🌵 Кактус:</b>\n{fmt_list(cactus_top, 'height_cm', 'см')}\n\n"
        f"<b>🐈 Кот:</b>\n{fmt_list(cat_top, 'mood_score', 'очков')}\n\n"
        f"<b>⚔️ Дуэли:</b>\n{fmt_list(duel_top, 'wins', 'побед')}"
    )
    await message.answer(text, reply_markup=kb_stats(), parse_mode="HTML")


@router.message(F.text == labels.MY_AWARDS)
async def handle_my_awards(message: Message):
    logger.info("Reply KB: 🎖️ Мои награды — user=%s", message.from_user.id)
    await cmd_awards(message)


# ── Help ────────────────────────────────────────────────────────────

@router.message(F.text == labels.FULL_HELP)
async def handle_full_help(message: Message):
    logger.info("Reply KB: 📖 Полная справка — user=%s", message.from_user.id)
    await message.answer(HELP_FULL, reply_markup=kb_help(), parse_mode="HTML")


@router.message(F.text == labels.GAMES_HELP)
async def handle_games_help(message: Message):
    logger.info("Reply KB: 🎮 О играх — user=%s", message.from_user.id)
    await message.answer(HELP_GAMES, reply_markup=kb_help(), parse_mode="HTML")


@router.message(F.text == labels.COMMANDS_HELP)
async def handle_commands_help(message: Message):
    logger.info("Reply KB: 📋 О командах — user=%s", message.from_user.id)
    await message.answer(HELP_FULL, reply_markup=kb_help(), parse_mode="HTML")
