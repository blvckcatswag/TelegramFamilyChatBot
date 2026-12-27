"""Scheduler construction and startup, owned by the application."""
from aiogram import Bot
from apscheduler.jobstores.sqlalchemy import SQLAlchemyJobStore
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.db.repositories import blackjack_history
from app.services.games.roulette.service import RouletteService
from app.services.power_report import POLL_MINUTES
from app.utils.helpers import KYIV_TZ, now_kyiv

from . import jobs
from .execution import BotExecutor, JobContext
from .reminders import restore_reminders
from .roulette import restore_active_roulettes
from .timers import Timers


def create_scheduler(database_url: str) -> AsyncIOScheduler:
    for prefix in ("postgres://", "postgresql://"):
        if database_url.startswith(prefix):
            database_url = "postgresql+psycopg2://" + database_url[len(prefix):]
            break
    return AsyncIOScheduler(
        jobstores={"default": SQLAlchemyJobStore(url=database_url)}, timezone=KYIV_TZ,
    )


async def start_scheduler(bot: Bot, timers: Timers, weather_time: str, roulette: RouletteService):
    scheduler = timers.scheduler
    scheduler.add_executor(BotExecutor(JobContext(bot, roulette)))
    setup_cron_jobs(scheduler, weather_time)
    scheduler.start(paused=True)
    # The application owns shutdown, including when restoration fails.
    turns = timers.clear_for_restore()
    await restore_reminders(bot, timers)
    await restore_active_roulettes(roulette, turns)
    scheduler.resume()


def setup_cron_jobs(s: AsyncIOScheduler, weather_time: str):
    s.add_job(jobs.refresh_cards, "cron", minute=f"*/{POLL_MINUTES}", id="electricity_refresh",
              replace_existing=True, max_instances=1, coalesce=True)

    # Weather broadcast — every day at configured time (Kyiv time)
    h, m = map(int, weather_time.split(":"))
    s.add_job(jobs.broadcast_weather, "cron", hour=h, minute=m, id="weather_broadcast", replace_existing=True)

    # Birthday check — every day at 08:00 Kyiv
    s.add_job(jobs.check_birthdays, "cron", hour=8, minute=0, id="birthday_check", replace_existing=True)

    # Проверяем пропуски при запуске и каждое утро после закрытия месяца.
    s.add_job(jobs.monthly_awards_job, "cron", hour=9, minute=0, next_run_time=now_kyiv(),
              id="monthly_awards", replace_existing=True, misfire_grace_time=None,
              coalesce=True, max_instances=1)

    s.add_job(blackjack_history.cleanup, "cron", hour=4, minute=10, id="blackjack_history_cleanup",
              replace_existing=True, misfire_grace_time=None, coalesce=True)

    # Cleanup old MessageAuthor records (older than 30 days) — every 1st of month at 03:00 Kyiv
    s.add_job(jobs.cleanup_message_authors, "cron", day=1, hour=3, minute=0,
              id="cleanup_message_authors", replace_existing=True)

    # Cat affinity decay — every day at 00:05 Kyiv (decrease affinity for inactive cats)
    s.add_job(jobs.decay_cat_affinity_job, "cron", hour=0, minute=5,
              id="cat_affinity_decay", replace_existing=True)

    # Weekly stats — every Sunday at 23:55 Kyiv
    s.add_job(jobs.weekly_stats_job, "cron", day_of_week="sun", hour=23, minute=55,
              id="weekly_stats", replace_existing=True)

    # Home order: nightly decay Tue-Sun at 01:00 Kyiv
    s.add_job(jobs.home_decay_job, "cron", day_of_week="tue-sun", hour=1, minute=0,
              id="home_decay", replace_existing=True)

    # Home order: Monday reset at 00:05 Kyiv (weekend chaos = 20%)
    s.add_job(jobs.home_weekly_reset_job, "cron", day_of_week="mon", hour=0, minute=5,
              id="home_weekly_reset", replace_existing=True)
