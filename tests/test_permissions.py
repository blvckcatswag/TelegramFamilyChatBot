"""Exercise the same permissions through commands, buttons and multi-step forms."""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.types import CallbackQuery, Chat, Message, User

from app.bot import handlers_core
from app.bot.handlers import reply_keyboards
from app.db import database
from app.db.repositories import birthdays, chats, settings, users
from app.services.access import AccessPolicy
from app.services.admin import handler as admin
from app.services.birthdays import handler as birthday_handlers
from app.services.feedback import handler as feedback
from app.services.weather import handler as weather

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def access(tmp_path):
    await database.init_db(f"sqlite:///{tmp_path / 'permissions.db'}")
    try:
        for chat_id, owner in [(-1, 10), (-2, 20)]:
            await chats.get_or_create_chat(chat_id, "Group", owner)
            for user in (10, 20):
                role = "owner" if user == owner else "user"
                await users.get_or_create_user(user, chat_id, role=role)
        yield AccessPolicy(99, users)
    finally:
        await database.close_db()


def message(chat_id=-1, user_id=10, text=""):
    return SimpleNamespace(
        chat=SimpleNamespace(id=chat_id, type="group"), message_id=42, sender_chat=None,
        from_user=SimpleNamespace(id=user_id), text=text, answer=AsyncMock(),
        edit_text=AsyncMock(), edit_reply_markup=AsyncMock(),
    )


def button(data, chat_id=-1, user_id=10):
    return SimpleNamespace(data=data, message=message(chat_id, 999),
                           from_user=SimpleNamespace(id=user_id), answer=AsyncMock())


async def test_unconfigured_admin_never_grants_override():
    for admin_id in (0, -1):
        assert not AccessPolicy(admin_id, users).is_superadmin(admin_id)


async def test_superadmin_bypasses_role_lookup():
    roles = AsyncMock()
    assert await AccessPolicy(99, roles).can_manage_chat(99, -1)
    roles.get_user_role.assert_not_awaited()


@pytest.mark.parametrize("chat_id, allowed", [(-1, True), (-2, False)])
async def test_chat_scope_is_shared_by_commands_and_buttons(access, chat_id, allowed):
    menu = message(chat_id)
    await reply_keyboards.handle_settings(menu, access)
    assert ("Настройки чата" in menu.answer.await_args.args[0]) is allowed

    initial = await settings.get_settings(chat_id)
    toggle = button("setting:games_enabled", chat_id)
    await handlers_core.cb_toggle_setting(toggle, access)
    updated = await settings.get_settings(chat_id)
    assert (initial["games_enabled"] != updated["games_enabled"]) is allowed

    await weather.cmd_weather_time(message(chat_id, text="/weather_time 14:15"), access)
    assert ((await settings.get_settings(chat_id))["weather_time"] == "14:15") is allowed

    await birthday_handlers.cmd_birthday_add(message(chat_id, text="/birthday_add Alex 12.04"), access)
    assert bool(await birthdays.get_birthdays(chat_id)) is allowed


async def test_toggle_cannot_replace_weather_time(access):
    initial = await settings.get_settings(-1)
    callback = button("setting:weather_time")
    await handlers_core.cb_toggle_setting(callback, access)
    callback.answer.assert_awaited_once_with("Неизвестная настройка.", show_alert=True)
    assert await settings.get_settings(-1) == initial


async def test_owner_change_during_birthday_form(access):
    state = AsyncMock()
    await birthday_handlers.cb_birthday_add(button("birthday:add"), state, access)
    await birthday_handlers.process_birthday_name(message(text="Alex"), state, access)
    state.set_state.assert_awaited_with(birthday_handlers.BirthdayForm.waiting_date)
    state.clear.reset_mock()
    assert await users.assign_owner(-1, 20, actor_id=10)
    await birthday_handlers.process_birthday_date(message(text="12.04"), state, access)
    state.clear.assert_awaited_once()
    state.get_data.assert_not_awaited()
    assert not await birthdays.get_birthdays(-1)
    state.get_data.return_value = {"name": "Alex"}
    await birthday_handlers.process_birthday_date(message(user_id=20, text="12.04"), state, access)
    row, = await birthdays.get_birthdays(-1)
    await birthday_handlers.cb_birthday_delete(button(f"birthday:del:{row['id']}"), access)
    assert len(await birthdays.get_birthdays(-1)) == 1


async def test_admin_summary_counts_only_requested_chat(access):
    query = message(user_id=99, text="/admin_chat -1")
    await admin.cmd_admin_chat(query, access)
    assert "Пользователей: 2" in query.answer.await_args.args[0]
    assert await chats.get_chat_summary(-3) is None


@pytest.mark.parametrize("chat_id, kind, actor, allowed", [
    (99, "private", 99, True),
    (11, "private", 99, False),
    (99, "private", 11, False),
    (-1, "group", 99, False),
])
async def test_feedback_reply_requires_admin_dm(chat_id, kind, actor, allowed):
    access = AccessPolicy(99, users)
    state = AsyncMock()
    click = button("feedback:reply:7:-1", chat_id, actor)
    click.message.chat.type = kind
    await feedback.cb_start_reply(click, state, access)
    assert state.set_state.await_count == int(allowed)
    if not allowed:
        reply = message(chat_id, actor, "Reply")
        reply.chat.type = kind
        await feedback.process_superadmin_reply(reply, state, access)
        state.clear.assert_awaited_once()
        state.get_data.assert_not_awaited()


async def test_aiogram_passes_actor_and_policy_to_settings_callback(access, monkeypatch):
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    monkeypatch.setattr(Message, "edit_reply_markup", AsyncMock())
    event = CallbackQuery(
        id="1", chat_instance="group", data="setting:games_enabled",
        from_user=User(id=10, first_name="Owner", is_bot=False),
        message=Message(message_id=1, date=1, chat=Chat(id=-1, type="group"),
                        from_user=User(id=999, first_name="Bot", is_bot=True)),
    )
    initial = await settings.get_settings(-1)
    await handlers_core.router.propagate_event("callback_query", event, access=access)
    assert (await settings.get_settings(-1))["games_enabled"] != initial["games_enabled"]


async def test_admin_can_reply_in_private_chat():
    access = AccessPolicy(99, users)
    state = AsyncMock()
    state.get_data.return_value = {"target_user_id": 10, "target_chat_id": -1}
    reply = message(99, 99, "Reply")
    reply.chat.type = "private"
    reply.bot = AsyncMock()
    await feedback.process_superadmin_reply(reply, state, access)
    state.clear.assert_awaited_once()
    reply.bot.send_message.assert_awaited_once()
    assert reply.bot.send_message.await_args.args[0] == 10
