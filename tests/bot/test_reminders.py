import pytest

from app.db import repositories as repo
from app.config import settings as cfg

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_reminder_delete_permissions(setup_chat):
    rid = await repo.create_reminder(CHAT_ID, USER_ID_2, "Own", "2030-01-01T10:00:00")
    assert not await repo.delete_reminder(rid, CHAT_ID, 333333)
    assert not await repo.delete_reminder(rid, -9, USER_ID_2)
    assert len(await repo.get_active_reminders(CHAT_ID)) == 1
    assert await repo.delete_reminder(rid, CHAT_ID, USER_ID_2)
    assert not await repo.delete_reminder(rid, CHAT_ID, USER_ID_2)
    rid = await repo.create_reminder(CHAT_ID, USER_ID_2, "Other", "2030-01-01T10:00:00")
    assert await repo.delete_reminder(rid, CHAT_ID, USER_ID_1)


@pytest.mark.asyncio
async def test_reminder_create_and_retrieve(setup_chat):
    rid = await repo.create_reminder(CHAT_ID, USER_ID_1, "Test reminder", "2026-12-25T09:00:00")
    assert rid is not None

    reminders = await repo.get_active_reminders(CHAT_ID)
    assert len(reminders) == 1
    assert reminders[0]["text"] == "Test reminder"


@pytest.mark.asyncio
async def test_reminder_deactivate(setup_chat):
    rid = await repo.create_reminder(CHAT_ID, USER_ID_1, "To deactivate", "2026-12-25T09:00:00")
    await repo.deactivate_reminder(rid)

    reminders = await repo.get_active_reminders(CHAT_ID)
    assert len(reminders) == 0


@pytest.mark.asyncio
async def test_reminder_delete(setup_chat):
    rid = await repo.create_reminder(CHAT_ID, USER_ID_1, "To delete", "2026-12-25T09:00:00")
    assert await repo.delete_reminder(rid, CHAT_ID, USER_ID_1)

    reminders = await repo.get_active_reminders(CHAT_ID)
    assert len(reminders) == 0


@pytest.mark.asyncio
async def test_reminder_limit(setup_chat):
    for i in range(cfg.MAX_REMINDERS_PER_CHAT):
        rid = await repo.create_reminder(CHAT_ID, USER_ID_1, f"Reminder {i}", "2026-12-25T09:00:00")
        assert rid is not None

    # Next one should fail
    rid = await repo.create_reminder(CHAT_ID, USER_ID_1, "Over limit", "2026-12-25T09:00:00")
    assert rid is None
