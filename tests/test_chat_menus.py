from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message, User

from app.bot.handlers import reply_keyboards
from app.bot.handlers_core import cmd_start
from app.bot.keyboards.reply import answer_menu, kb_games
from app.services import electricity as power
from app.services.access import AccessPolicy

pytestmark = pytest.mark.asyncio


def message(chat, user=10, mid=42, kind=None):
    kind = kind or ("private" if chat > 0 else "supergroup")
    return Message(message_id=mid, date=123, chat={"id": chat, "type": kind},
                   from_user=User(id=user, is_bot=False, first_name="Test"))


@pytest.mark.parametrize("kind", ["group", "supergroup"])
async def test_menu_targets_the_trigger_message(monkeypatch, kind):
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    await reply_keyboards.handle_games(message(-1, 10, 51, kind))
    await reply_keyboards.handle_weather_menu(message(-1, 11, 52, kind))
    for call, mid in zip(answer.await_args_list, [51, 52], strict=True):
        assert call.kwargs["reply_markup"].selective is True
        params = call.kwargs["reply_parameters"]
        assert params.message_id == mid
        assert params.allow_sending_without_reply is False
    assert answer.await_args_list[0].kwargs["reply_markup"] != answer.await_args_list[1].kwargs["reply_markup"]


async def test_private_start_is_unchanged_and_mentions_do_not_target_bystanders(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    await cmd_start(message(10))
    assert not answer.await_args.kwargs["reply_markup"].selective
    assert "reply_parameters" not in answer.await_args.kwargs
    await answer_menu(message(-1), "Топ · @other", reply_markup=kb_games())
    assert "reply_markup" not in answer.await_args.kwargs


@pytest.mark.parametrize("chat", [10, -2])
async def test_new_chat_has_only_picker_and_no_alerts(integration_db, monkeypatch, chat):
    fetch = AsyncMock()
    monkeypatch.setattr(power, "fetch", fetch)
    db = await power.get_db()
    await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
    await power.save(-1, 10, "pl", "4.2")
    msg = SimpleNamespace(chat=SimpleNamespace(id=chat), answer=AsyncMock(), bot=AsyncMock())
    await power.show(msg, 10)
    text = msg.answer.await_args.args[0]
    assert "Выберите город" in text and "3.1" not in text and "5.1" not in text
    assert "sv:ky" in str(msg.answer.await_args.kwargs["reply_markup"])
    assert await power.morning_summary(chat, {}) == ""
    assert not await db.fetchval("SELECT COUNT(*) FROM ElectricityCard")
    await db.execute("INSERT INTO ElectricityCard VALUES ($1,10,42)", chat)
    await power.refresh_cards(msg.bot)
    assert "Выберите город" in msg.bot.edit_message_text.await_args.kwargs["text"]
    msg.bot.send_message.assert_not_awaited()
    fetch.assert_not_awaited()


async def test_only_superadmin_can_bind_one_group(integration_db, monkeypatch):
    show = AsyncMock()
    monkeypatch.setattr(power, "show", show)
    monkeypatch.setattr(Message, "answer", AsyncMock())
    access = AccessPolicy(10, AsyncMock())
    await power.family_mode(message(-1, 99), access)
    await power.family_mode(message(10), access)
    assert not await power.is_family(-1)
    show.assert_not_awaited()
    await power.family_mode(message(-1), access)
    assert await power.is_family(-1)
    await power.family_mode(message(-2), access)
    assert await power.is_family(-2)
    assert not await power.is_family(-1)
    assert not await power.is_family(10)


async def test_region_picker_and_line_validation(integration_db, monkeypatch):
    monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": False}))
    schedule = AsyncMock(return_value=("🟢 Свет есть", None))
    monkeypatch.setattr(power, "schedule", schedule)
    cb = SimpleNamespace(data="sv:ky", message=AsyncMock(), from_user=SimpleNamespace(id=10),
                         answer=AsyncMock(), bot=AsyncMock())
    cb.message.chat.id = 10
    cb.message.message_id = 42
    await power.choose(cb)
    keys = cb.message.edit_reply_markup.await_args.kwargs["reply_markup"].inline_keyboard
    assert "sv:ky:60.1" in [button.callback_data for row in keys for button in row]
    cb.data = "sv:ky:1.2"
    await power.choose(cb)
    cb.answer.assert_awaited_with("Неизвестная линия")
    cb.data = "sv:ky:60.1"
    await power.choose(cb)
    text = cb.bot.edit_message_text.await_args.kwargs["text"]
    assert "Киев · 60.1" in text and "Полтава" not in text and "Ахтырка" not in text
    assert schedule.await_args.args[1:3] == ("dtek-kem", "60.1")
    await power.save(10, 10, "lv", "1.2")
    summary = await power.morning_summary(10, {})
    assert "Львовская обл. 1.2" in summary and "Киев 60.1" not in summary


async def test_opening_picker_does_not_replace_another_members_schedule(integration_db, monkeypatch):
    db = await power.get_db()
    await power.save(-2, 10, "pl", "4.2")
    await db.execute("INSERT INTO ElectricityCard VALUES (-2,10,42)")
    monkeypatch.setattr(power, "fetch", AsyncMock(return_value={"demo": True}))
    msg = SimpleNamespace(chat=SimpleNamespace(id=-2), answer=AsyncMock(), bot=AsyncMock())
    await power.show(msg, 11)
    assert "Выберите город" in msg.answer.await_args.args[0]
    assert "Полтава 4.2" in await power.morning_summary(-2, {})
    assert await db.fetchval("SELECT user_id FROM ElectricityCard WHERE chat_id=-2") == 10
    msg.bot.edit_message_reply_markup.assert_not_awaited()


async def test_family_group_migration_preserves_lines(integration_db):
    from app.db.repositories import chats

    db = await power.get_db()
    await chats.get_or_create_chat(-10, "Family", 10)
    await db.execute("INSERT INTO ElectricityFamily VALUES (1,-10)")
    await power.save(-10, 10, "pl", "2.2")
    await chats.migrate_chat(-10, -20)
    assert not await power.is_family(-10)
    family, lines = await power.selected_lines(-20, 11)
    assert family and lines == {"od": "3.1", "ok": "5.1", "pl": "2.2"}
