"""Stable entry points for APScheduler jobs persisted before and after upgrades."""
from . import broadcasts, reminders
from .execution import current_job
from .maintenance import (
    cleanup_message_authors as cleanup_message_authors,
    decay_cat_affinity_job as decay_cat_affinity_job,
    home_decay_job as home_decay_job,
    home_weekly_reset_job as home_weekly_reset_job,
)


async def deliver_reminder(chat_id: int, reminder_id: int, text: str):
    await reminders.deliver_reminder(current_job.get().bot, chat_id, reminder_id, text)


async def refresh_cards():
    from app.services.electricity import refresh_cards as refresh
    await refresh(current_job.get().bot)


async def broadcast_weather():
    await broadcasts.broadcast_weather(current_job.get().bot)


async def check_birthdays():
    await broadcasts.check_birthdays(current_job.get().bot)


async def monthly_awards_job():
    await broadcasts.monthly_awards_job(current_job.get().bot)


async def quote_of_the_day():
    await broadcasts.quote_of_the_day(current_job.get().bot)


async def weekly_stats_job():
    await broadcasts.weekly_stats_job(current_job.get().bot)


async def roulette_turn_timeout(chat_id: int):
    from app.services.games.roulette import handle_turn_timeout
    context = current_job.get()
    await handle_turn_timeout(chat_id, context.bot, context.timers)


async def roulette_collect_timeout(chat_id: int):
    from app.services.games.roulette import handle_collect_timeout
    context = current_job.get()
    await handle_collect_timeout(chat_id, context.bot, context.timers)
