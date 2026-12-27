"""Разные языки участников и общих меню не должны мешать друг другу."""

import asyncio
from string import Formatter
from unittest.mock import AsyncMock

import pytest
from aiogram.types import CallbackQuery, Message

from app.bot import handlers_core
from app.bot.keyboards import labels
from app.bot.middleware import RegisterMiddleware
from app.db.repositories import chats, locales, users
from app.i18n import UK_GAMES, UK_HELP, current, languages, personal, shared
from app.services.access import AccessPolicy
from app.texts import blackjack, cactus, cat, games, home, roulette
from app.texts import help as help_texts


def _strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (tuple, list)):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str) and any("А" <= ch <= "я" for ch in value):
        yield value


def test_game_and_help_sources_have_translations():
    for module in (blackjack, cactus, cat, games, home, roulette, help_texts):
        catalog = UK_HELP if module is help_texts else UK_GAMES
        for key, value in vars(module).items():
            if not key.isupper():
                continue
            for source in _strings(value):
                assert source in catalog, (module.__name__, key, source)
                assert _parameters(source) == _parameters(catalog[source])
    assert handlers_core.HELP_TEXT in UK_HELP
    assert "От халепа! Перебір." in UK_GAMES[blackjack.BJ_BUST]
    assert labels.HOME_BY_LABEL["🧹 Підмести"] == labels.HOME_BY_LABEL["🧹 Подмести"]


def _parameters(text):
    return sorted((key, fmt) for _, key, fmt, _ in Formatter().parse(text) if key)


def _message(chat_id, code=None):
    return Message(
        message_id=12, date=1, text="/menu",
        chat={"id": chat_id, "type": "group" if chat_id < 0 else "private"},
        from_user={"id": 11, "first_name": "Іван", "is_bot": False, "language_code": code},
    )


@pytest.mark.asyncio
async def test_auto_remembers_last_explicit_telegram_code(integration_db):
    async def handle(event, data):
        return current.get()

    register = RegisterMiddleware()
    assert await register(handle, _message(-1, "ru"), {}) == "ru"
    assert await register(handle, _message(-2, "uk"), {}) == "uk"
    assert await register(handle, _message(-1), {}) == "uk"
    await locales.set_personal(11, "uk")
    assert await register(handle, _message(-2, "ru"), {}) == "uk"
    await locales.set_personal(11, "auto")
    assert await locales.destination_locale(11) == "ru"


@pytest.mark.asyncio
async def test_concurrent_locales_and_public_menu(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)

    async def visit(author, group):
        with languages(author, group):
            await asyncio.sleep(0)
            before = answer.await_count
            await handlers_core.cmd_menu(_message(-1, author))
            assert answer.await_count == before + 1
            expected = "Головне меню" if group == "uk" else "Главное меню"
            assert expected in answer.await_args.args[0]
            assert current.get() == personal.get() == author
            assert shared.get() == group

    await asyncio.gather(visit("ru", "uk"), visit("uk", "ru"))
    assert current.get() == personal.get() == shared.get() == "ru"


@pytest.mark.asyncio
async def test_only_owner_sees_group_language(integration_db, monkeypatch):
    from app.bot.handlers.reply_keyboards import handle_settings

    await chats.get_or_create_chat(-1)
    await users.get_or_create_user(11, -1)
    access = AccessPolicy(11, users)
    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    await handle_settings(_message(-1), access)
    assert "group_language:" not in str(answer.await_args.kwargs["reply_markup"])
    assert await users.assign_owner(-1, 11)
    await handle_settings(_message(-1), access)
    assert "group_language:uk" in str(answer.await_args.kwargs["reply_markup"])


@pytest.mark.asyncio
async def test_private_language_card_tracks_explicit_choice(integration_db, monkeypatch):
    edit = AsyncMock()
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(Message, "answer", AsyncMock())
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    msg = _message(11, "ru")
    callback = CallbackQuery(id="1", from_user=msg.from_user, chat_instance="test",
                             message=msg, data="language:uk")
    await handlers_core.choose_language(callback)
    assert "Українська" in edit.await_args.args[0]
    buttons = edit.await_args.kwargs["reply_markup"].inline_keyboard
    assert [b.callback_data for row in buttons for b in row if "✅" in b.text] == ["language:uk"]


def _callback(chat_id):
    msg = _message(chat_id, "ru")
    return CallbackQuery(id="1", from_user=msg.from_user, chat_instance="test", message=msg)


@pytest.mark.asyncio
@pytest.mark.parametrize("superadmin", [11, 12])
async def test_private_settings_access(integration_db, monkeypatch, superadmin):
    from app.bot.handlers.reply_keyboards import handle_settings

    await chats.get_or_create_chat(11)
    answer, edit = AsyncMock(), AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    access = AccessPolicy(superadmin, users)
    await handle_settings(_message(11), access)
    assert answer.await_count == (2 if superadmin == 11 else 1)
    assert "group_language:" not in str(answer.await_args_list)
    await handlers_core.cb_menu_settings(_callback(11), access)
    assert edit.await_count == int(superadmin == 11)
    assert "group_language:" not in str(edit.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["ru", "auto"])
async def test_first_owner_current_language(integration_db, mode):
    from types import SimpleNamespace

    from app.services.admin.handler import on_bot_added

    await locales.user_locale(11, "ru", remember=True)
    await locales.set_personal(11, mode)
    event = _message(-1, "uk")
    bot = AsyncMock()
    creator = event.from_user.model_copy(update={"language_code": None})
    bot.get_chat_administrators.return_value = [SimpleNamespace(status="creator", user=creator)]
    await on_bot_added(event, bot)
    assert await locales.destination_locale(-1) == ("ru" if mode == "ru" else "uk")


@pytest.mark.asyncio
async def test_limit_respects_override(integration_db, monkeypatch):
    from app.bot.middleware import RateLimitMiddleware

    await locales.set_personal(11, "uk")
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    limiter = RateLimitMiddleware(limit=1)
    for _ in range(3):
        await limiter(AsyncMock(), _callback(11), {})
    assert answer.await_count == 2
    assert "Занадто" in answer.await_args.args[0]


@pytest.mark.asyncio
async def test_parallel_limited_callbacks_share_personal_locale(monkeypatch):
    from app.bot.middleware import RateLimitMiddleware

    started, release = asyncio.Event(), asyncio.Event()

    async def load(*args):
        started.set()
        await release.wait()
        return "uk"

    lookup = AsyncMock(side_effect=load)
    answer = AsyncMock()
    monkeypatch.setattr(locales, "user_locale", lookup)
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    limiter = RateLimitMiddleware(limit=1)
    await limiter(AsyncMock(), _callback(11), {})
    first = asyncio.create_task(limiter(AsyncMock(), _callback(11), {}))
    await asyncio.wait_for(started.wait(), 1)
    second = asyncio.create_task(limiter(AsyncMock(), _callback(11), {}))
    await asyncio.sleep(0)
    release.set()
    await asyncio.gather(first, second)
    lookup.assert_awaited_once()
    assert answer.await_count == 2
    assert all("Занадто" in call.args[0] for call in answer.await_args_list)


@pytest.mark.asyncio
@pytest.mark.parametrize(("author", "group"), [("ru", "uk"), ("uk", "ru")])
async def test_empty_public_cards(integration_db, monkeypatch, author, group):
    from app.i18n import tr
    from app.services.birthdays.handler import cb_birthday_list
    from app.services.reminders.handler import cb_remind_list
    from app.services.weather import handler as weather

    edit = AsyncMock()
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    monkeypatch.setattr(weather.weather_repo, "get_weather_cities", AsyncMock(return_value=[]))
    service = AsyncMock()
    service.list_active.return_value = []
    with languages(author, group):
        for handler, args, key in [
            (weather.cb_weather_now, (), "weather.get_weather_for_chat"),
            (cb_remind_list, (service,), "reminders.cmd_reminders"),
            (cb_birthday_list, (AccessPolicy(11, users),), "birthdays.cmd_birthdays"),
        ]:
            await handler(_callback(-1), *args)
            assert edit.await_args.args[0] == tr(key, locale=group)
            assert current.get() == author


@pytest.mark.asyncio
@pytest.mark.parametrize("from_bot", [True, False])
async def test_group_personal_language_shows_both_languages(integration_db, monkeypatch, from_bot):
    answer, edit = AsyncMock(), AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    source = _message(-1)
    if from_bot:
        author = source.from_user.model_copy(update={"is_bot": True, "id": 333})
        source = source.model_copy(update={"from_user": author})
    await handlers_core.show_language(source, 11)
    buttons = answer.await_args.kwargs["reply_markup"]
    msg = source.model_copy(update={"reply_to_message": source, "reply_markup": buttons})
    cb = CallbackQuery(id="1", from_user=_message(-1).from_user, chat_instance="test",
                       message=msg, data=buttons.inline_keyboard[0][0].callback_data)
    await handlers_core.choose_language(cb)
    text = edit.await_args.args[0]
    assert "Особиста мова" in text and "Українська" in text
    assert "Мова групи" in text and "Русский" in text and "/menu" in text
    assert "✅" in edit.await_args.kwargs["reply_markup"].inline_keyboard[0][0].text
    other = cb.from_user.model_copy(update={"id": 12})
    await handlers_core.choose_language(cb.model_copy(update={"from_user": other}))
    assert edit.await_count == 1


@pytest.mark.asyncio
async def test_group_keyboard_hint_keeps_reply_menu(monkeypatch):
    from app.bot.handlers.reply_keyboards import handle_games

    answer = AsyncMock()
    monkeypatch.setattr(Message, "answer", answer)
    with languages("uk", "ru"):
        for handler in (handlers_core.cmd_start, handle_games):
            await handler(_message(-1))
            assert "/menu" in answer.await_args.args[0] and "у відповідь" in answer.await_args.args[0]
            assert answer.await_args.kwargs["reply_markup"].selective
        await handle_games(_message(11))
        assert "у відповідь" not in answer.await_args.args[0]
