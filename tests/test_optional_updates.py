"""События Telegram без автора, текста или доступного сообщения."""
from unittest.mock import AsyncMock

import pytest
from aiogram.types import CallbackQuery, Chat, InaccessibleMessage, Message, User

from app.bot.handlers_core import cb_toggle_setting
from app.db.database import Database
from app.services.games.blackjack.handlers import cmd_blackjack
from app.services.games.duel import cmd_duel
from app.services.games.roulette.handlers import cb_shoot
from app.texts.core import BUTTON_UNAVAILABLE

pytestmark = pytest.mark.asyncio
CHAT = Chat(id=-10, type="supergroup")
USER = User(id=17, first_name="Игрок", is_bot=False)


@pytest.mark.parametrize("message", [
    None,
    InaccessibleMessage(chat=CHAT, message_id=10, date=0),
])
async def test_unavailable_callback_cannot_change_settings_or_start_game(monkeypatch, message):
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    for handler, data in [(cb_toggle_setting, "setting:games_enabled"),
                          (cmd_blackjack, "game:blackjack"), (cb_shoot, "roulette:shoot:1:2")]:
        dependency = AsyncMock()
        click = CallbackQuery(id="1", from_user=USER, chat_instance="test", data=data, message=message)
        await handler(click, dependency)
        answer.assert_awaited_once_with(BUTTON_UNAVAILABLE)
        assert not dependency.mock_calls
        answer.reset_mock()


async def test_missing_callback_data_does_not_advance_turn(monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    message = Message(chat=CHAT, message_id=1, date=1)
    click = CallbackQuery(id="1", from_user=USER, chat_instance="test", message=message)
    roulette = AsyncMock()
    await cb_shoot(click, roulette)
    roulette.shoot.assert_not_awaited()
    answer.assert_awaited_once_with(BUTTON_UNAVAILABLE)


@pytest.mark.parametrize("fields", [{"text": "/duel"}, {"from_user": USER}])
async def test_duel_requires_sender_and_text(fields):
    message = Message(chat=CHAT, message_id=1, date=1, **fields)
    bot, duels = AsyncMock(), AsyncMock()
    await cmd_duel(message, bot, duels)
    assert not bot.mock_calls and not duels.mock_calls


async def test_closed_database_has_explicit_error(tmp_path):
    db = Database()
    await db.connect(f"sqlite:///{tmp_path / 'closed.db'}")
    await db.close()
    with pytest.raises(RuntimeError, match="SQLite database is not connected"):
        await db.fetchval("SELECT 1")
