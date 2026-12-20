from unittest.mock import AsyncMock, MagicMock

import pytest

from app.db import repositories as repo

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
@pytest.mark.parametrize("legacy", [False, True])
async def test_chat_migration_with_optional_archive(setup_chat, legacy):
    from app.db.database import get_db

    db = await get_db()
    if legacy:
        await db.execute("CREATE TABLE Quote (chat_id INTEGER REFERENCES Chat(chat_id))")
        await db.execute("INSERT INTO Quote VALUES ($1)", CHAT_ID)
    await repo.get_settings(CHAT_ID)
    await repo.update_setting(CHAT_ID, "weather_time", "11:15")
    new_id = CHAT_ID - 1
    await repo.chats.migrate_chat(CHAT_ID, new_id)
    assert (await repo.get_settings(new_id))["weather_time"] == "11:15"
    if legacy:
        assert await db.fetchval("SELECT chat_id FROM Quote") == new_id


@pytest.mark.asyncio
async def test_owner_registration_and_transfer(setup_chat):
    assert not await repo.assign_owner(CHAT_ID, USER_ID_2)
    assert not await repo.assign_owner(CHAT_ID, USER_ID_2, actor_id=USER_ID_2)
    assert await repo.assign_owner(CHAT_ID, USER_ID_2, actor_id=USER_ID_1)
    assert not await repo.assign_owner(CHAT_ID, USER_ID_1, actor_id=USER_ID_1)
    assert await repo.get_user_role(USER_ID_2, CHAT_ID) == "owner"
    assert await repo.get_user_role(USER_ID_1, CHAT_ID) == "user"
    chat = await repo.get_or_create_chat(CHAT_ID, "Test", USER_ID_1)
    assert chat["owner_user_id"] == USER_ID_2


@pytest.mark.asyncio
async def test_bot_added_uses_verified_creator(setup_db):
    from app.services.admin.handler import on_bot_added
    from aiogram.types import User
    adder = User(id=USER_ID_2, first_name="Member", is_bot=False)
    creator = User(id=USER_ID_1, first_name="Creator", is_bot=False)
    event = MagicMock(from_user=adder, chat=MagicMock(id=CHAT_ID, type="group"))
    event.chat.title = "Group"
    bot = AsyncMock()
    bot.get_chat_administrators.return_value = []
    await on_bot_added(event, bot)
    assert await repo.get_user_role(USER_ID_2, CHAT_ID) == "user"
    bot.get_chat_administrators.return_value = [MagicMock(status="creator", user=creator)]
    await on_bot_added(event, bot)
    assert await repo.get_user_role(USER_ID_1, CHAT_ID) == "owner"
    assert await repo.get_user_role(USER_ID_2, CHAT_ID) == "user"


@pytest.mark.asyncio
async def test_settings_toggle(setup_chat):
    settings = await repo.get_settings(CHAT_ID)
    assert settings["weather_enabled"] == 1

    await repo.update_setting(CHAT_ID, "weather_enabled", 0)
    settings = await repo.get_settings(CHAT_ID)
    assert settings["weather_enabled"] == 0


@pytest.mark.asyncio
async def test_user_roles(setup_chat):
    role = await repo.get_user_role(USER_ID_1, CHAT_ID)
    assert role == "owner"

    role = await repo.get_user_role(USER_ID_2, CHAT_ID)
    assert role == "user"

    await repo.set_user_role(USER_ID_2, CHAT_ID, "owner")
    role = await repo.get_user_role(USER_ID_2, CHAT_ID)
    assert role == "owner"


@pytest.mark.asyncio
async def test_chat_ban(setup_chat):
    assert await repo.is_chat_banned(CHAT_ID) is False

    await repo.set_chat_banned(CHAT_ID, True)
    assert await repo.is_chat_banned(CHAT_ID) is True

    await repo.set_chat_banned(CHAT_ID, False)
    assert await repo.is_chat_banned(CHAT_ID) is False


@pytest.mark.asyncio
async def test_settings_flags_are_booleans(setup_chat):
    settings = await repo.get_settings(CHAT_ID)
    assert settings["games_enabled"] is True
    await repo.update_setting(CHAT_ID, "games_enabled", False)
    assert (await repo.get_settings(CHAT_ID))["games_enabled"] is False
