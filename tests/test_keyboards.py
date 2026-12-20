from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiogram.types import Message

from app.bot.handlers import reply_keyboards
from app.bot.keyboards import reply
from app.services import electricity
from app.texts.home import HOME_ACTIONS, HOME_TEXTS


@pytest.mark.asyncio
async def test_reply_buttons_have_one_matching_route():
    menus = (
        reply.kb_start, reply.kb_menu, reply.kb_games, reply.kb_cat, reply.kb_home,
        reply.kb_reminders, reply.kb_weather, reply.kb_quotes, reply.kb_stats, reply.kb_help,
    )
    handlers = reply_keyboards.router.message.handlers + electricity.router.message.handlers
    bot = AsyncMock()
    for menu in menus:
        buttons = [button.text for row in menu().keyboard for button in row]
        assert len(buttons) == len(set(buttons)), menu.__name__
        for text in buttons:
            message = Message(message_id=1, date=1, chat={"id": 1, "type": "private"}, text=text)
            matches = []
            for handler in handlers:
                matched, _ = await handler.check(message, bot=bot)
                if matched:
                    matches.append(handler.callback.__name__)
            assert len(matches) == 1, (text, matches)


@pytest.mark.asyncio
async def test_home_buttons_dispatch_their_action(monkeypatch):
    perform = AsyncMock()
    monkeypatch.setattr(reply_keyboards, "_do_home_action", perform)
    assert HOME_ACTIONS.keys() == HOME_TEXTS.keys()
    buttons = [button.text for row in reply.kb_home().keyboard for button in row]
    for key, (emoji, label) in HOME_ACTIONS.items():
        message = SimpleNamespace(text=f"{emoji} {label}")
        assert message.text in buttons
        await reply_keyboards.handle_home_action(message)
        perform.assert_awaited_with(message, key)
