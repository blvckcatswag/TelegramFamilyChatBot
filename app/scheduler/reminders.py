from app.db.repositories.locales import delivery_locale
from app.i18n import tr
import logging
from datetime import datetime
from html import escape

from aiogram import Bot

from app.services.reminders.service import ReminderScheduler
from app.utils.helpers import KYIV_TZ, now_kyiv

from app.db.repositories import reminders as reminders_repo

logger = logging.getLogger(__name__)


async def deliver_reminder(bot: Bot, chat_id: int, reminder_id: int, text: str):
    try:
        await bot.send_message(chat_id, tr(
            "scheduler.reminders.deliver_reminder",
            text=escape(text),
            locale=await delivery_locale(chat_id),
        ), parse_mode="HTML")
    except Exception as e:
        logger.error(f"Failed to deliver reminder {reminder_id}: {e}")

    await reminders_repo.deactivate_reminder(reminder_id)


async def restore_reminders(bot: Bot, timers: ReminderScheduler):
    reminders = await reminders_repo.get_all_active_reminders()
    restored = 0

    for r in reminders:
        run_at = datetime.fromisoformat(r["run_at"])
        # Ensure timezone awareness
        if run_at.tzinfo is None:
            run_at = run_at.replace(tzinfo=KYIV_TZ)
        if run_at <= now_kyiv():
            # Overdue — deliver immediately
            await deliver_reminder(bot, r["chat_id"], r["id"], r["text"])
        else:
            await timers.schedule_reminder(r["id"], r["chat_id"], r["text"], run_at)
            restored += 1

    logger.info(f"Restored {restored} reminders")
