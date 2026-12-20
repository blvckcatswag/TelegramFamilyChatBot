"""Reminder use cases independent of Telegram and APScheduler."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from app.models.content import Reminder


class ReminderStore(Protocol):
    async def create_reminder(self, chat_id: int, user_id: int, text: str, run_at: str) -> int | None: ...
    async def get_active_reminders(self, chat_id: int) -> list[Reminder]: ...
    async def delete_reminder(self, reminder_id: int, chat_id: int, actor_id: int) -> bool: ...


class ReminderScheduler(Protocol):
    async def schedule_reminder(self, reminder_id: int, chat_id: int, text: str, run_at: datetime) -> None: ...
    def remove_reminder_job(self, reminder_id: int) -> None: ...


@dataclass(frozen=True)
class ReminderService:
    store: ReminderStore
    scheduler: ReminderScheduler

    async def create(self, chat_id: int, user_id: int, text: str, run_at: datetime) -> int | None:
        reminder_id = await self.store.create_reminder(chat_id, user_id, text, run_at.isoformat())
        if reminder_id is not None:
            await self.scheduler.schedule_reminder(reminder_id, chat_id, text, run_at)
        return reminder_id

    async def list_active(self, chat_id: int) -> list[Reminder]:
        return await self.store.get_active_reminders(chat_id)

    async def delete(self, reminder_id: int, chat_id: int, actor_id: int) -> bool:
        if not await self.store.delete_reminder(reminder_id, chat_id, actor_id):
            return False
        self.scheduler.remove_reminder_job(reminder_id)
        return True


def parse_reminder_time(text: str, now: datetime) -> datetime | None:
    """Interpret a bare time as its next occurrence in the caller's timezone."""
    text = text.strip()
    for fmt in ("%d.%m.%Y %H:%M", "%d.%m %H:%M", "%H:%M"):
        try:
            if fmt == "%d.%m %H:%M":
                parsed = datetime.strptime(f"{now.year} {text}", "%Y " + fmt)
            else:
                parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%H:%M":
            candidate = now.replace(hour=parsed.hour, minute=parsed.minute, second=0, microsecond=0)
            return candidate if candidate > now else candidate + timedelta(days=1)
        return parsed.replace(tzinfo=now.tzinfo)
    return None
