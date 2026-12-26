from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message, User

from app.bot.handlers import reply_keyboards
from app.bot.handlers_core import cmd_start
from app.bot.keyboards.reply import answer_menu, kb_games
from app.services import electricity as power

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


async def test_private_start_is_unchanged_and_mentions_do_not_target_bystanders(monkeypatch, integration_db):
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

    msg = SimpleNamespace(chat=SimpleNamespace(id=chat), answer=AsyncMock(), bot=AsyncMock())
    msg.answer.return_value.message_id = 42
    await power.show(msg, 10)
    if chat < 0:
        assert "Линий пока нет" in msg.answer.await_args.args[0]
        assert "sg:add" in str(msg.answer.await_args.kwargs["reply_markup"])
        assert not await power.morning_summary(chat, {})
        await power.refresh_cards(msg.bot)
        msg.bot.edit_message_text.assert_not_awaited()
        fetch.assert_not_awaited()
        return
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
    cb = SimpleNamespace(data="sg:add", message=msg, from_user=SimpleNamespace(id=11),
                         bot=msg.bot, answer=AsyncMock())
    msg.message_id = 42
    await power.choose(cb)
    assert "Выберите город" in msg.answer.await_args.args[0]
    monkeypatch.setattr(power, "queue_schedule", AsyncMock(return_value=None))
    assert "Полтава 4.2" in await power.morning_summary(-2, {})
    assert await db.fetchval("SELECT user_id FROM ElectricityCard WHERE chat_id=-2") == 10
    msg.bot.edit_message_reply_markup.assert_not_awaited()


async def test_family_group_migration_preserves_lines(integration_db):
    from app.db.repositories import chats

    db = await power.get_db()
    await chats.get_or_create_chat(-10, "Family", 10)
    await db.execute("DELETE FROM ElectricityMigration")
    await db.execute("INSERT INTO ElectricityFamily VALUES (1,-10)")
    await db.execute("INSERT INTO ElectricityLine VALUES (-10,0,'pl','2.2')")
    await power.store.migrate_legacy(db)
    await power.save(-10, 10, "pl", "2.2")
    await chats.migrate_chat(-10, -20)
    assert not await power.selected_lines(-10, 10)
    lines = await power.selected_lines(-20, 10)
    assert {row["city"]: row["line"] for row in lines} == {"od": "3.1", "ok": "5.1", "pl": "2.2"}
    await power.store.leave(-20, 10)
    rows = await power.selected_lines(-20, 10)
    assert len(rows) == 3
    await power.save(-20, 10, "pl", "2.2")
    version = next(q["version"] for q in await power.store.queues(-20) if q["city"] == "pl")
    await power.store.modify(-20, 10, version, "unpin")
    version = next(q["version"] for q in await power.store.queues(-20) if q["city"] == "pl")
    assert await power.store.modify(-20, 10, version, "delete") != power.store.DELETED
    await db.execute("""INSERT INTO "User"(chat_id,user_id,role) VALUES(-20,10,'owner')""")
    assert await power.store.modify(-20, 10, version, "delete") == power.store.DELETED
    await power.store.migrate_legacy(db)
    assert {row["city"] for row in await power.selected_lines(-20, 10)} == {"od", "ok"}


async def test_legacy_visibility_and_hidden_lines(integration_db):
    from app.db.database import close_db, init_db

    db = await power.get_db()
    await db.execute("DELETE FROM ElectricityMigration")
    await db.execute("INSERT INTO ElectricityFamily VALUES (1,-1)")
    await db.execute("INSERT INTO ElectricityCard VALUES (-1,10,42),(-2,20,43)")
    await db.execute("INSERT INTO ElectricityMute VALUES (-1,'od')")
    await db.execute("""INSERT INTO ElectricityLine VALUES
        (-1,0,'pl','2.1'),(-1,10,'pl','3.1'),(-1,10,'od','4.1'),(-1,11,'pl','5.1'),
        (-2,20,'ky','1.1'),(-2,21,'ky','2.1')""")
    await close_db()
    await init_db(integration_db)
    rows = await power.store.queues(-1, 10)
    assert {(q["city"], q["line"], q["user_id"]) for q in rows} == {
        ("od", "4.1", 10), ("pl", "3.1", 10), ("ok", "5.1", None)}
    muted = next(q for q in rows if q["city"] == "od")
    assert not muted["warning"] and not muted["changes"]
    assert [q["line"] for q in await power.store.queues(-2)] == ["1.1"]
    db = await power.get_db()
    assert await db.fetchval("SELECT line FROM ElectricityLine WHERE user_id=21") == "2.1"


async def test_merge_groups_with_overlapping_queues(integration_db):
    from app.db.repositories import chats

    db = await power.get_db()
    for chat in (-10, -20):
        await chats.get_or_create_chat(chat)
    await power.save(-10, 1, "pl", "1.1")
    await power.store.leave(-20, 7)
    await power.save(-20, 2, "pl", "1.1")
    await power.save(-10, 1, "pl", "2.1")
    await db.execute("UPDATE ElectricityWatch SET changes=2 WHERE user_id=1")
    await db.execute("UPDATE ElectricityQueue SET warning=0 WHERE chat_id=-10")
    await db.execute("INSERT INTO ElectricityCard VALUES (-10,1,42),(-20,2,43)")
    await chats.migrate_chat(-10, -20)
    assert not await power.store.queues(-10)
    rows = await power.store.queues(-20, 1)
    assert len(rows) == 2
    assert all(q["personal_changes"] == 2 and q["warning"] == 0 for q in rows)
    assert (await power.store.queues(-20, 2))[0]["user_id"] == 2
    assert await db.fetchval("SELECT message_id FROM ElectricityCard WHERE chat_id=-20") == 43
