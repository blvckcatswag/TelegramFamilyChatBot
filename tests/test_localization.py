import re
from string import Formatter
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message

from app.bot.keyboards.reply import kb_start
from app.bot.middleware import RegisterMiddleware
from app.db import database
from app.db.repositories import chats, locales, users
from app.i18n import RU, UK, current, languages, plural, shared, telegram_locale
from app.scheduler import reminders


def test_catalogs():
    assert RU.keys() == UK.keys()
    for key, text in RU.items():
        def fields(template):
            return sorted((name, fmt) for _, name, fmt, _ in Formatter().parse(template) if name)

        assert fields(text) == fields(UK[key]), key
        assert re.findall(r"</?\w+", text) == re.findall(r"</?\w+", UK[key]), key
    assert [plural(n) for n in (1, 2, 5, 11, 21, 22, 25, 111, 1.5)] == [
        "one", "few", "many", "many", "one", "few", "many", "many", "other",
    ]
    assert all(telegram_locale(code) == "uk" for code in ("uk", "uk-UA", "UK_ua"))
    assert all(telegram_locale(code) == "ru" for code in (None, "", "ua", "en", "ukrainian"))


@pytest.mark.asyncio
async def test_update_scope_and_owner_transfer(integration_db):
    async def handle(event, data):
        return current.get(), shared.get(), kb_start().keyboard[1][0].text

    async def update(uid, code="uk", chat=-10):
        event = Message(message_id=uid, date=1, chat={"id": chat, "type": "group"},
                        from_user={"id": uid, "first_name": "Маша", "is_bot": False, "language_code": code})
        return await RegisterMiddleware()(handle, event, {})

    assert await update(1) == ("uk", "ru", "🎮 Ігри")
    assert await users.assign_owner(-10, 1)
    await locales.set_personal(2, "ru")
    assert await update(2) == ("ru", "uk", "🎮 Игры")
    assert await update(2, chat=-12) == ("ru", "ru", "🎮 Игры")
    assert not await locales.set_group(-10, 2, "ru")
    assert await users.assign_owner(-10, 2, actor_id=1)
    assert not await locales.set_group(-10, 1, "ru")
    await chats.migrate_chat(-10, -11)
    await database.close_db()
    await database.init_db(integration_db)
    assert await locales.destination_locale(-11) == "uk"
    assert await locales.destination_locale(2) == "ru"
    assert await locales.set_group(-11, 2, "ru")
    await locales.set_personal(2, "auto")
    assert await locales.destination_locale(2) == "uk"
    assert await update(2, chat=-11) == ("uk", "ru", "🎮 Ігри")
    assert current.get() == shared.get() == "ru"


@pytest.mark.asyncio
async def test_reminder_language_at_delivery(integration_db, monkeypatch, caplog):
    await chats.get_or_create_chat(-1)
    await users.get_or_create_user(1, -1)
    assert await users.assign_owner(-1, 1)
    bot = AsyncMock()
    with languages("ru", "ru"):
        assert await locales.set_group(-1, 1, "uk")
        await reminders.deliver_reminder(bot, -1, 1, "Игры <text>")
    assert bot.send_message.await_args.args[1] == "🔔 <b>Нагадування!</b>\n\nИгры &lt;text&gt;"
    monkeypatch.setattr(locales, "destination_locale", AsyncMock(side_effect=RuntimeError("secret text")))
    await reminders.deliver_reminder(bot, -1, 2, "Игры")
    assert bot.send_message.await_args.args[1] == "🔔 <b>Напоминание!</b>\n\nИгры"
    assert "secret text" not in caplog.text
