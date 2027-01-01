from app.i18n import language, tr
import asyncio
from functools import partial
import os
import sys
import logging
from aiogram import Bot, Dispatcher
from aiogram.exceptions import (
    TelegramConflictError, TelegramNetworkError, TelegramRetryAfter,
    TelegramServerError, TelegramUnauthorizedError,
)
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.client.default import DefaultBotProperties
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeAllGroupChats

import sentry_sdk
from app.config.logging_config import setup_logging
from app.config import settings as cfg
from app.config.settings import BOT_TOKEN
from app.miniapp.runtime import serve
from app.polling import PollingLockLost, polling_lock
from app.db.database import init_db, close_db
from app.db.repositories import users
from app.services.access import AccessPolicy
from app.diagnostics import measure_telegram
from app.services.health import install_health
from app.bot.middleware import RegisterMiddleware, RateLimitMiddleware
from app.bot.error_handler import router as error_router
from app.bot.handlers_core import router as core_router
from app.services.games.cactus import router as cactus_router
from app.services.games.cat import router as cat_router
from app.services.games.duel import router as duel_router, show_expired_duel
from app.services.games.duel_service import Duels
from app.services.games.roulette.service import RouletteService
from app.services.games.roulette.handlers import router as roulette_router
from app.services.games.blackjack.table_handlers import watch
from app.services.games.blackjack.routes import router as blackjack_router
from app.services.games.blackjack.handlers import show_split_timeout, show_timeout
from app.services.games.blackjack.loans import Loans
from app.services.games.blackjack.service import BlackjackService
from app.db.repositories import blackjack as blackjack_accounts
from app.services.games.home import router as home_router
from app.services.reminders.handler import router as reminders_router
from app.services.reminders.service import ReminderService
from app.db.repositories import reminders as reminder_store
from app.scheduler.timers import Timers
from app.services.electricity import router as electricity_router
from app.services.weather.handler import router as weather_router
from app.services.translator.handler import router as translator_router
from app.services.birthdays.handler import router as birthdays_router
from app.services.reactions.handler import router as reactions_router
from app.services.awards.handler import router as awards_router
from app.services.admin.handler import router as admin_router
from app.services.feedback.handler import router as feedback_router
from app.services.feedback.export import router as feedback_export_router
from app.services.donate.handler import router as donate_router
from app.bot.handlers.reply_keyboards import router as reply_kb_router
from app.scheduler.runtime import create_scheduler, start_scheduler

setup_logging()
logger = logging.getLogger(__name__)


def _polling_diagnostics(record: logging.LogRecord) -> dict:
    # aiogram передаёт исключение в аргументах лога без exc_info.
    # Не форматируем запись и не копируем произвольный текст ответа Telegram.
    args = record.args
    error = args[1] if isinstance(args, tuple) and len(args) == 2 else None
    known = (TelegramServerError, TelegramNetworkError, TelegramConflictError,
             TelegramUnauthorizedError, TelegramRetryAfter)
    kind = type(error).__name__ if type(error) in known else "Unknown"
    reason = " · Bad Gateway" if isinstance(error, TelegramServerError) and error.message == "Bad Gateway" else ""
    return {
        "message": f"Telegram getUpdates · {kind}{reason}",
        "tags": {"telegram.method": "GetUpdates", "telegram.error": kind},
        "fingerprint": ["telegram-polling", kind],
    }


def sanitize_event(event, hint):
    """Keep stack locations only. Exception strings and logs may contain chat data."""
    clean = {key: event[key] for key in ("event_id", "timestamp", "level", "environment",
                                         "platform", "release") if key in event}
    errors = []
    for exc in event.get("exception", {}).get("values", []):
        frames = []
        for frame in exc.get("stacktrace", {}).get("frames", []):
            location = {k: frame[k] for k in ("module", "function", "lineno") if k in frame}
            module = location.get("module") or ""
            if module.startswith("app.") or module in ("main", "__main__"):
                location["in_app"] = True
                location["filename"] = module.replace(".", "/") + ".py"
                clean["culprit"] = f"{module}.{location.get('function', '?')}"
            frames.append(location)
        errors.append({"type": exc.get("type", "Error"), "stacktrace": {"frames": frames}})
    if errors:
        clean["exception"] = {"values": errors}
        info = hint.get("exc_info")
        if info and isinstance(info[1], TelegramRetryAfter):
            error = info[1]
            clean["tags"] = {"telegram.method": type(error.method).__name__}
            clean["extra"] = {"retry_after_seconds": int(error.retry_after)}
    else:
        record = hint.get("log_record")
        if (isinstance(record, logging.LogRecord) and record.name == "aiogram.dispatcher"
                and record.msg == "Failed to fetch updates - %s: %s"):
            clean.update(_polling_diagnostics(record))
        elif isinstance(record, logging.LogRecord) and record.name.startswith("app."):
            source = f"{record.name}.{record.funcName}:{record.lineno}"
            clean["message"] = f"Ошибка в {source}"
            clean["fingerprint"] = ["bot-log", source]
        else:
            clean["message"] = "Bot error"
    return clean


if cfg.SENTRY_DSN:
    sentry_sdk.init(
        dsn=cfg.SENTRY_DSN,
        traces_sample_rate=0,
        environment=cfg.SENTRY_ENVIRONMENT,
        send_default_pii=False,
        include_local_variables=False,
        max_breadcrumbs=0,
        before_send=sanitize_event,
        before_send_transaction=lambda event, hint: None,
    )
    logger.info("Sentry initialized.")

def bot_commands() -> list[BotCommand]:
    return [
        BotCommand(command="language", description=tr("language.personal")),
        BotCommand(command="menu", description=tr("main.bot_commands")),
        BotCommand(command="help", description=tr("main.bot_commands_2")),
        BotCommand(command="cancel", description=tr("main.bot_commands_3")),
        BotCommand(command="cactus", description=tr("main.bot_commands_4")),
        BotCommand(command="cat", description=tr("main.bot_commands_5")),
        BotCommand(command="cat_pet", description=tr("main.bot_commands_6")),
        BotCommand(command="cat_play", description=tr("main.bot_commands_7")),
        BotCommand(command="home", description=tr("main.bot_commands_8")),
        BotCommand(command="duel", description=tr("main.bot_commands_9")),
        BotCommand(command="roulette", description=tr("main.bot_commands_10")),
        BotCommand(command="blackjack", description=tr("main.bot_commands_11")),
        BotCommand(command="history", description=tr("history.button")),
        BotCommand(command="weekly", description=tr("main.bot_commands_12")),
        BotCommand(command="balance", description=tr("main.bot_commands_13")),
        BotCommand(command="top_blackjack", description=tr("main.bot_commands_14")),
        BotCommand(command="remind", description=tr("main.bot_commands_15")),
        BotCommand(command="reminders", description=tr("main.bot_commands_16")),
        BotCommand(command="bot_svet", description=tr("main.bot_commands_17")),
        BotCommand(command="weather", description=tr("main.bot_commands_18")),
        BotCommand(command="mystats", description=tr("main.bot_commands_19")),
        BotCommand(command="top", description=tr("main.bot_commands_20")),
        BotCommand(command="birthdays", description=tr("main.bot_commands_21")),
        BotCommand(command="status", description=tr("main.bot_commands_22")),
        BotCommand(command="feedback", description=tr("main.bot_commands_23")),
        BotCommand(command="donate", description=tr("main.bot_commands_24")),
    ]


BOT_COMMANDS = bot_commands()


async def main():
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN is not set! Check your .env file.")
        return

    bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    bot.session.middleware(measure_telegram)
    try:
        async with polling_lock(cfg.DATABASE_URL, bot.id):
            try:
                await init_db()
                logger.info("Database initialized.")
                await run_bot(bot)
            finally:
                await close_db()
    finally:
        await bot.session.close()
        logger.info("Bot stopped.")


async def run_bot(bot: Bot):
    scheduler = create_scheduler(cfg.DATABASE_URL)
    timers = Timers(scheduler)
    roulette = RouletteService(bot, timers)
    duels = Duels(cfg.DUEL_ACCEPT_TIMEOUT, partial(show_expired_duel, bot))
    await blackjack_accounts.refund_solo()
    blackjack = BlackjackService(
        blackjack_accounts, partial(show_timeout, bot), escrow=blackjack_accounts,
        on_split_timeout=partial(show_split_timeout, bot),
    )
    await blackjack.restore_solos()
    await blackjack.restore_splits()
    dp = Dispatcher(
        access=AccessPolicy(cfg.SUPERADMIN_ID, users),
        storage=MemoryStorage(), reminder_service=ReminderService(reminder_store, timers),
        roulette=roulette, duels=duels, blackjack=blackjack, loans=Loans(),
    )

    install_health(dp, scheduler)

    # Register middleware
    limiter = RateLimitMiddleware()
    for observer in (dp.message, dp.callback_query, dp.message_reaction):
        observer.outer_middleware(limiter)
    dp.message.middleware(RegisterMiddleware())
    dp.callback_query.middleware(RegisterMiddleware())

    # Include routers (order matters — admin and core first, translator last)
    # reply_kb_router must come before all FSM routers so that pressing a nav
    # button while in any FSM state is intercepted here first (middleware clears
    # the state), and never falls through to a waiting FSM handler.
    dp.include_router(error_router)
    dp.include_router(admin_router)
    dp.include_router(core_router)
    dp.include_router(electricity_router)
    dp.include_router(reply_kb_router)
    dp.include_router(cactus_router)
    dp.include_router(cat_router)
    dp.include_router(duel_router)
    dp.include_router(roulette_router)
    dp.include_router(blackjack_router)
    dp.include_router(home_router)
    dp.include_router(reminders_router)
    dp.include_router(weather_router)
    dp.include_router(birthdays_router)
    dp.include_router(reactions_router)
    dp.include_router(awards_router)
    dp.include_router(feedback_router)
    dp.include_router(feedback_export_router)
    dp.include_router(donate_router)
    # Translator must be last — it catches all text messages
    dp.include_router(translator_router)

    # Register bot commands for input bar menu
    for locale in ("ru", "uk"):
        code = "uk" if locale == "uk" else None
        with language(locale):
            commands = bot_commands()
            await bot.set_my_commands(commands, language_code=code)
            await bot.set_my_commands(commands, language_code=code, scope=BotCommandScopeAllGroupChats())
            if cfg.SUPERADMIN_ID:
                superadmin_commands = commands + [
                    BotCommand(command="health", description=tr("main.run_bot")),
                    BotCommand(command="backlog", description=tr("main.run_bot_2")),
                    BotCommand(command="export_bugs", description=tr("main.run_bot_3")),
                ]
                await bot.set_my_commands(superadmin_commands, language_code=code, scope=BotCommandScopeChat(chat_id=cfg.SUPERADMIN_ID))
    logger.info("Bot commands registered.")

    try:
        async with serve(bot, blackjack):
            table_timer = asyncio.create_task(watch(bot))
            try:
                await start_scheduler(bot, timers, cfg.DEFAULT_WEATHER_TIME, roulette)
                logger.info("Scheduler started.")
                await poll_until_stopped(dp, bot)
            finally:
                table_timer.cancel()
                await asyncio.gather(table_timer, return_exceptions=True)
    finally:
        await duels.close()
        await blackjack.close()
        if scheduler.running:
            scheduler.shutdown()


async def poll_until_stopped(dp: Dispatcher, bot: Bot):
    # Let aiogram stop its own getUpdates task before closing the pool.
    polling = asyncio.create_task(dp.start_polling(
        bot, allowed_updates=dp.resolve_used_update_types(), close_bot_session=False,
    ))
    try:
        await asyncio.shield(polling)
    except asyncio.CancelledError:
        if not polling.done():
            try:
                await dp.stop_polling()
            except RuntimeError:
                # Cancelled before the dispatcher started.
                polling.cancel()
            await asyncio.gather(polling, return_exceptions=True)
        raise


def run():
    try:
        asyncio.run(main())
    except PollingLockLost:
        # asyncio.run has drained polling tasks. Rebuild routers, timers and the
        # database pool in a clean interpreter, without depending on Railway.
        logger.warning("Restarting after loss of the PostgreSQL polling lock")
        os.environ["BOT_LOCK_RESTARTS"] = str(int(os.getenv("BOT_LOCK_RESTARTS", "0")) + 1)
        os.execv(sys.executable, [sys.executable, *sys.argv])


if __name__ == "__main__":
    run()
