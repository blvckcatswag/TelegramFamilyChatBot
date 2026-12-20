from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.games.roulette.views import _edit_msg, _edit_or_send, _collecting_text, _playing_text, _final_text

from .sample_data import CHAT_ID


def test_roulette_collecting_text():
    game = {
        "players": [{"id": 1, "name": "Alice"}, {"id": 2, "name": "Bob"}],
        "phase": "collecting",
    }
    text = _collecting_text(game)
    assert "Alice" in text
    assert "Bob" in text
    assert "Участники (2)" in text


def test_roulette_playing_text():
    game = {
        "shot_count": 2, "results": ["✅ Alice выжил"],
        "play_order": [{"id": 2, "name": "Bob"}],
        "current_idx": 0, "phase": "playing",
    }
    text = _playing_text(game)
    assert "Выстрел 3 из 6" in text
    assert "Bob" in text
    assert "ТВОЙ ХОД" in text


def test_roulette_final_text():
    game = {"results": ["✅ Alice выжил", "💀 Bob убит"]}
    text = _final_text(game)
    assert "ФИНАЛ" in text
    assert "Alice" in text
    assert "Bob" in text


@pytest.mark.asyncio
async def test_roulette_edit_msg_success():
    """_edit_msg возвращает True при успехе."""
    bot = AsyncMock()
    result = await _edit_msg(bot, CHAT_ID, 1, "test text")
    assert result is True
    bot.edit_message_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_roulette_edit_msg_not_modified():
    """_edit_msg возвращает True для 'message is not modified'."""
    from aiogram.exceptions import TelegramBadRequest
    bot = AsyncMock()
    bot.edit_message_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message is not modified"
    )
    result = await _edit_msg(bot, CHAT_ID, 1, "same text")
    assert result is True


@pytest.mark.asyncio
async def test_roulette_edit_msg_failure():
    """_edit_msg возвращает False при ошибке."""
    from aiogram.exceptions import TelegramBadRequest
    bot = AsyncMock()
    bot.edit_message_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message to edit not found"
    )
    result = await _edit_msg(bot, CHAT_ID, 1, "text")
    assert result is False


@pytest.mark.asyncio
async def test_roulette_edit_or_send_fallback():
    """_edit_or_send отправляет новое сообщение если edit не удался."""
    from aiogram.exceptions import TelegramBadRequest
    bot = AsyncMock()
    bot.edit_message_text.side_effect = TelegramBadRequest(
        method=MagicMock(), message="Bad Request: message to edit not found"
    )
    sent_msg = MagicMock()
    sent_msg.message_id = 999
    bot.send_message.return_value = sent_msg

    new_msg_id = await _edit_or_send(bot, CHAT_ID, 1, "fallback text")

    bot.send_message.assert_awaited_once()
    assert new_msg_id == 999
