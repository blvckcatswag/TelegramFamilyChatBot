import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message, TelegramObject

from app.i18n import group_language, help_text, tr


class _DeleteTriggerMiddleware(BaseMiddleware):
    """Удаляет сообщение с кнопкой после обработки и сбрасывает активный FSM-флоу.

    Сброс состояния нужен чтобы нажатие любой кнопки навигации прерывало
    текущий ввод (напоминание, фидбек, донат, дни рождения и тд).
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        if isinstance(event, Message):
            if event.from_user is None:
                return
            logger.info("Reply KB: user=%s", event.from_user.id)
        state: FSMContext | None = data.get("state")
        if state and await state.get_state() is not None:
            await state.clear()

        result = await handler(event, data)
        if not isinstance(event, Message):
            return result
        if event.text in labels.variants(labels.SETTINGS):
            return result
        try:
            await event.delete()
        except Exception:
            pass
        return result

from app.bot.keyboards import labels
from app.bot.keyboards.inline import settings_kb, weather_cities_delete_kb
from app.bot.keyboards.reply import (
    answer_menu,
    group_menu_hint,
    kb_cat,
    kb_games,
    kb_help,
    kb_home,
    kb_menu,
    kb_reminders,
    kb_start,
    kb_stats,
    kb_weather,
)
from app.db.repositories import cactus as cactus_repo
from app.db.repositories import cat as cat_repo
from app.db.repositories import duels as duels_repo
from app.db.repositories import reactions as reactions_repo
from app.db.repositories import roulette as roulette_repo
from app.db.repositories import settings as settings_repo
from app.db.repositories import weather as weather_repo
from app.services.access import AccessPolicy
from app.services.awards.handler import cmd_awards
from app.services.donate.handler import cmd_donate
from app.services.feedback.handler import cmd_feedback
from app.services.games.blackjack.handlers import cmd_blackjack
from app.services.games.blackjack.service import BlackjackService
from app.services.games.cactus import play_cactus
from app.services.games.cat import _send_cat
from app.services.games.home import _do_home_action, cmd_home
from app.services.games.roulette.handlers import cmd_roulette
from app.services.games.roulette.service import RouletteService
from app.services.reminders.handler import cmd_remind, cmd_reminders
from app.services.reminders.service import ReminderService
from app.services.weather.handler import WeatherAddCity, get_weather_for_chat
from app.texts.help import HELP_FULL, HELP_GAMES

router = Router()
router.message.middleware(_DeleteTriggerMiddleware())
logger = logging.getLogger(__name__)

# ── Navigation ──────────────────────────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.MENU)))
async def handle_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_menu"),
        reply_markup=kb_menu(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.BACK_TO_START)))
async def handle_back_to_start(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_back_to_start"),
        reply_markup=kb_start(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.BACK_TO_MENU)))
async def handle_back_to_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_menu"),
        reply_markup=kb_menu(), parse_mode="HTML",
    )


# ── Level 1 → Level 2 navigation ───────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.GAMES)))
async def handle_games(message: Message):
    await answer_menu(
        message,
        group_menu_hint(message, tr("reply.handle_games")),
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.REMINDERS_MENU)))
async def handle_reminders_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_reminders_menu"),
        reply_markup=kb_reminders(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.WEATHER_MENU)))
async def handle_weather_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_weather_menu"),
        reply_markup=kb_weather(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.STATS_MENU)))
async def handle_stats_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_stats_menu"),
        reply_markup=kb_stats(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.HELP_MENU)))
async def handle_help_menu(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_help_menu"),
        reply_markup=kb_help(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.FEEDBACK)))
async def handle_feedback(message: Message, state: FSMContext):
    await cmd_feedback(message, state)


@router.message(F.text.in_(labels.variants(labels.DONATE)))
async def handle_donate(message: Message):
    await cmd_donate(message)


@router.message(F.text.in_(labels.variants(labels.SETTINGS)))
async def handle_settings(message: Message, access: AccessPolicy):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id
    from app.bot.handlers_core import show_language
    await show_language(message, user_id)
    if not await access.can_manage_chat(user_id, chat_id):
        return
    settings = await settings_repo.get_settings(chat_id)
    async with group_language():
        await message.answer(tr("reply.handle_settings_2"), reply_markup=settings_kb(settings, owner=await access.owns_group(user_id, chat_id)), parse_mode="HTML")


# ── Games ───────────────────────────────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.CACTUS)))
async def handle_cactus(message: Message, bot: Bot):
    await play_cactus(message, bot)


@router.message(F.text.in_(labels.variants(labels.CAT)))
async def handle_cat(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_cat"),
        reply_markup=kb_cat(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.CAT_FEED)))
async def handle_cat_feed(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "feed")


@router.message(F.text.in_(labels.variants(labels.CAT_PET)))
async def handle_cat_pet(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "pet")


@router.message(F.text.in_(labels.variants(labels.CAT_PLAY)))
async def handle_cat_play(message: Message, bot: Bot):
    if message.from_user is None:
        return
    await _send_cat(message, bot, message.from_user.id, "play")


@router.message(F.text.in_(labels.variants(labels.BACK_TO_GAMES)))
async def handle_back_to_games(message: Message):
    await answer_menu(
        message,
        group_menu_hint(message, tr("reply.handle_games")),
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.DUEL)))
async def handle_duel(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_duel"),
        reply_markup=kb_games(), parse_mode="HTML",
    )


@router.message(F.text.in_(labels.variants(labels.ROULETTE)))
async def handle_roulette(message: Message, roulette: RouletteService):
    await cmd_roulette(message, roulette)


@router.message(F.text.in_(labels.variants(labels.BLACKJACK)))
async def handle_blackjack(message: Message, blackjack: BlackjackService):
    await cmd_blackjack(message, blackjack)


@router.message(F.text.in_(labels.variants(labels.HOME)))
async def handle_home(message: Message):
    await answer_menu(
        message,
        tr("reply.handle_home"),
        reply_markup=kb_home(), parse_mode="HTML",
    )
    await cmd_home(message)


@router.message(F.text.in_(set(labels.HOME_BY_LABEL)))
async def handle_home_action(message: Message):
    if message.text is None:
        return
    await _do_home_action(message, labels.HOME_BY_LABEL[message.text])


@router.message(F.text.in_(labels.variants(labels.TOP_GAMES)))
async def handle_top_games(message: Message):
    chat_id = message.chat.id
    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return tr("reply.fmt_list")
        return "\n".join(
            f"  {i}. {it.get('first_name') or it.get('username') or '?'} — {it[val_key]} {unit}"
            for i, it in enumerate(items, 1)
        )

    text = (
        tr(
            "reply.handle_top_games",
            cactus_ranking=fmt_list(cactus_top, 'height_cm', 'см'),
            cat_ranking=fmt_list(cat_top, 'mood_score', tr("core.points")),
            duel_ranking=fmt_list(duel_top, 'wins', tr("core.wins")),
        )
    )
    await answer_menu(message, text, reply_markup=kb_games(), parse_mode="HTML")


# ── Reminders ───────────────────────────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.CREATE_REMINDER)))
async def handle_create_reminder(message: Message, state: FSMContext):
    await cmd_remind(message, state)


@router.message(F.text.in_(labels.variants(labels.MY_REMINDERS)))
async def handle_my_reminders(message: Message, reminder_service: ReminderService):
    await cmd_reminders(message, reminder_service)


# ── Weather ─────────────────────────────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.WEATHER_NOW)))
async def handle_weather_now(message: Message):
    text = await get_weather_for_chat(message.chat.id)
    await answer_menu(message, text, reply_markup=kb_weather(), parse_mode="HTML")


@router.message(F.text.in_(labels.variants(labels.ADD_CITY)))
async def handle_add_city(message: Message, state: FSMContext):
    await state.set_state(WeatherAddCity.waiting_city)
    await message.answer(tr("reply.handle_add_city"))


@router.message(F.text.in_(labels.variants(labels.DEL_CITY)))
async def handle_del_city(message: Message):
    cities = await weather_repo.get_weather_cities(message.chat.id)
    if not cities:
        await answer_menu(message, tr("reply.handle_del_city"), reply_markup=kb_weather())
        return
    await message.answer(
        tr("reply.handle_del_city_2"),
        reply_markup=weather_cities_delete_kb(cities),
    )


# ── Stats ───────────────────────────────────────────────────────────


@router.message(F.text.in_(labels.variants(labels.MY_PROFILE)))
async def handle_my_profile(message: Message):
    if message.from_user is None:
        return
    chat_id = message.chat.id
    user_id = message.from_user.id
    cactus = await cactus_repo.get_cactus(chat_id, user_id)
    cat = await cat_repo.get_cat(chat_id, user_id)
    duel_stats = await duels_repo.get_duel_stats(chat_id, user_id)
    roulette_survived = await roulette_repo.get_roulette_survival_count(chat_id, user_id)
    reactions_received = await reactions_repo.get_my_reactions_count(chat_id, user_id)
    text = (
        tr(
            "reply.handle_my_profile",
            display_name=message.from_user.first_name,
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
    await answer_menu(message, text, reply_markup=kb_stats(), parse_mode="HTML")


@router.message(F.text.in_(labels.variants(labels.LEADERBOARD)))
async def handle_leaderboard(message: Message):
    chat_id = message.chat.id
    cactus_top = await cactus_repo.get_cactus_top(chat_id, 5)
    cat_top = await cat_repo.get_cat_top(chat_id, 5)
    duel_top = await duels_repo.get_duel_top(chat_id, 5)

    def fmt_list(items, val_key, unit):
        if not items:
            return tr("reply.fmt_list")
        return "\n".join(
            f"  {i}. {it.get('first_name') or it.get('username') or '?'} — {it[val_key]} {unit}"
            for i, it in enumerate(items, 1)
        )

    text = (
        tr(
            "reply.handle_top_games",
            cactus_ranking=fmt_list(cactus_top, 'height_cm', 'см'),
            cat_ranking=fmt_list(cat_top, 'mood_score', tr("core.points")),
            duel_ranking=fmt_list(duel_top, 'wins', tr("core.wins")),
        )
    )
    await answer_menu(message, text, reply_markup=kb_stats(), parse_mode="HTML")


@router.message(F.text.in_(labels.variants(labels.MY_AWARDS)))
async def handle_my_awards(message: Message):
    await cmd_awards(message)


# ── Help ────────────────────────────────────────────────────────────

@router.message(F.text.in_(labels.variants(labels.FULL_HELP)))
async def handle_full_help(message: Message):
    await answer_menu(message, help_text(HELP_FULL), reply_markup=kb_help(), parse_mode="HTML")


@router.message(F.text.in_(labels.variants(labels.GAMES_HELP)))
async def handle_games_help(message: Message):
    await answer_menu(message, help_text(HELP_GAMES), reply_markup=kb_help(), parse_mode="HTML")


@router.message(F.text.in_(labels.variants(labels.COMMANDS_HELP)))
async def handle_commands_help(message: Message):
    await answer_menu(message, help_text(HELP_FULL), reply_markup=kb_help(), parse_mode="HTML")
