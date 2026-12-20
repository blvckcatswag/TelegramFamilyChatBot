"""Reminder use cases, time rules and aiogram dependency injection."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock

import pytest
from aiogram import Bot, Dispatcher
from aiogram.types import Message, Update, User, Chat

from app.bot.handlers.reply_keyboards import handle_my_reminders
from app.services.reminders.handler import cmd_reminders
from app.services.reminders.service import ReminderService, parse_reminder_time


NOW = datetime(2028, 2, 28, 15, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize(("text", "expected"), [
    ("16:05", NOW.replace(hour=16, minute=5)),
    ("15:00", NOW.replace(day=29)),
    ("14:00", NOW.replace(day=29, hour=14)),
    ("29.02 18:00", NOW.replace(day=29, hour=18)),
    ("01.03.2028 11:30", NOW.replace(month=3, day=1, hour=11, minute=30)),
    ("31.02 12:00", None),
    ("25:00", None),
])
def test_parse_time(text, expected):
    assert parse_reminder_time(text, NOW) == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("result", [None, 42])
async def test_schedule_only_after_successful_insert(result):
    store = AsyncMock()
    store.create_reminder.return_value = result
    scheduler = AsyncMock()
    service = ReminderService(store, scheduler)
    assert await service.create(-1, 2, "text", NOW) == result
    store.create_reminder.assert_awaited_once_with(-1, 2, "text", NOW.isoformat())
    if result is None:
        scheduler.schedule_reminder.assert_not_awaited()
    else:
        scheduler.schedule_reminder.assert_awaited_once_with(result, -1, "text", NOW)


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed", [True, False])
async def test_remove_job_only_after_authorized_delete(allowed):
    store = AsyncMock()
    store.delete_reminder.return_value = allowed
    scheduler = Mock()
    service = ReminderService(store, scheduler)
    assert await service.delete(42, -1, 2) is allowed
    store.delete_reminder.assert_awaited_once_with(42, -1, 2)
    if allowed:
        scheduler.remove_reminder_job.assert_called_once_with(42)
    else:
        scheduler.remove_reminder_job.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("handler", [cmd_reminders, handle_my_reminders])
async def test_aiogram_injects_service_for_both_entry_points(handler, monkeypatch):
    store = AsyncMock()
    store.get_active_reminders.return_value = []
    dp = Dispatcher(reminder_service=ReminderService(store, Mock()))
    dp.message.register(handler)
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    message = Message(message_id=1, date=NOW, chat=Chat(id=-1, type="group"),
                      from_user=User(id=2, first_name="Test", is_bot=False), text="/reminders")
    async with Bot("123456:offline") as bot:
        await dp.feed_update(bot, Update(update_id=1, message=message))
    store.get_active_reminders.assert_awaited_once_with(-1)
    answer.assert_awaited_once()
