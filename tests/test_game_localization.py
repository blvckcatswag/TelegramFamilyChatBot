from unittest.mock import AsyncMock

import pytest

from app.db.repositories import chats, locales, users
from app.i18n import language, languages
from app.models.awards import Month
from app.services.awards.views import from_rows, render
from app.services.games import cat_service
from app.services.games.blackjack.engine import BlackjackGame, Result
from app.services.games.blackjack.handlers import show_timeout
from app.services.games.blackjack.views import render_round


def test_render_blackjack_and_historical_awards():
    cards = BlackjackGame(100, ["K♠", "8♥", "6♣"], ["K♣", "7♥"])
    rows = [{"user_id": 42, "award_type": "duel_master", "value": "22 победы", "first_name": "Игры"}]
    with language("uk"):
        text, keyboard = render_round(cards, Result.BUST, 900)
        assert "От халепа! Перебір. Жадібність таки підвела." in text
        assert "-100💰" in text and "900💰" in text
        assert keyboard.inline_keyboard[0][0].callback_data == "game:blackjack"
        awards = render(Month(2026, 12), from_rows(rows))
        assert "Дуеліст" in awards and "22 перемоги" in awards and "Игры" in awards
    assert "22 победы" in render(Month(2026, 12), from_rows(rows))


@pytest.mark.asyncio
async def test_third_cat_action_in_ukrainian(integration_db, monkeypatch):
    await chats.get_or_create_chat(-42)
    await users.get_or_create_user(1, -42)
    monkeypatch.setattr(cat_service.random, "random", lambda: 0.5)
    with language("uk"):
        assert "обожнює тебе" in cat_service._affinity_bar(90)
        for action in ("feed", "pet", "play"):
            text = await cat_service.play_cat(-42, 1, action)
        assert "Прихильність" in text and "звикає" in text


@pytest.mark.asyncio
async def test_timeout_uses_group_language_at_delivery(integration_db):
    await chats.get_or_create_chat(-42)
    await users.get_or_create_user(1, -42)
    assert await users.assign_owner(-42, 1)
    bot = AsyncMock()
    with languages("ru", "ru"):
        assert await locales.set_group(-42, 1, "uk")
        await show_timeout(bot, -42, 9)
    call = bot.edit_message_text.await_args
    assert "Час вийшов" in call.args[0]
    assert "Зіграти" in call.kwargs["reply_markup"].inline_keyboard[0][0].text
