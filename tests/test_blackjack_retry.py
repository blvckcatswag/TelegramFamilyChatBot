import asyncio
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.exceptions import TelegramRetryAfter
from aiogram.methods import EditMessageText
from aiogram.types import CallbackQuery, Chat, Message, User

from app.services.games.blackjack import handlers
from app.services.games.blackjack.engine import BlackjackGame
from app.services.games.blackjack.service import BlackjackService, InvalidMove

pytestmark = pytest.mark.asyncio
KEY = (7, 7)


def click(data):
    user = User(id=7, first_name="Alice", is_bot=False)
    return CallbackQuery(
        id="1", chat_instance="private", data=data, from_user=user,
        message=Message(message_id=42, date=123456, chat=Chat(id=7, type="private")),
    )


def limited(seconds=3):
    return TelegramRetryAfter(method=EditMessageText(chat_id=7, message_id=42, text="test"),
                              message="Flood control", retry_after=seconds)


@pytest_asyncio.fixture
async def game(monkeypatch):
    store = AsyncMock()
    store.get_blackjack_profile.return_value = {"balance": 500}
    store.update_blackjack_balance.return_value = 600
    service = BlackjackService(store, AsyncMock())
    monkeypatch.setattr(handlers.settings, "get_settings", AsyncMock(return_value={"games_enabled": True}))
    monkeypatch.setattr(handlers, "sleep", AsyncMock())
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())
    monkeypatch.setattr(Message, "edit_text", AsyncMock())
    try:
        yield service
    finally:
        await service.close()


@pytest.mark.parametrize(("delay", "notice"), [(1, "обмежив оновлення"), (61, "Спробуй ще раз")])
async def test_resume_retry_notice_uses_personal_locale(game, monkeypatch, delay, notice):
    from app.i18n import languages

    monkeypatch.setattr(handlers.sentry_sdk, "capture_exception", lambda *args, **kwargs: None)
    game.open(KEY, 42)
    token, _ = game.offer(KEY)
    Message.edit_text.side_effect = [limited(delay), None]
    with languages("uk", "ru"):
        await handlers.manage_game(click(f"bj:resume:{token}"), game)
    assert notice in CallbackQuery.answer.await_args_list[0].args[0]


async def test_open_retries_edit_only(game):
    Message.edit_text.side_effect = [limited(), None]
    await handlers.cmd_blackjack(click("game:blackjack"), game)
    handlers.sleep.assert_awaited_once_with(3)
    assert Message.edit_text.await_args_list[0] == Message.edit_text.await_args_list[1]
    assert game.sessions[KEY].message_id == 42
    game.accounts.get_blackjack_profile.assert_awaited_once()
    game.accounts.update_blackjack_balance.assert_not_awaited()
    CallbackQuery.answer.assert_awaited_once()


async def test_limit_does_not_leave_phantom_session(game, monkeypatch):
    reports = []
    monkeypatch.setattr(handlers.sentry_sdk, "capture_exception",
                        lambda exc, level: reports.append((exc.retry_after, level)))
    Message.edit_text.side_effect = limited()
    await handlers.cmd_blackjack(click("game:blackjack"), game)
    assert Message.edit_text.await_count == 3
    assert handlers.sleep.await_count == 2
    assert reports == [(3, "warning")]
    assert not game.sessions
    assert game.reserve(KEY, 42)


async def test_settlement_is_not_replayed_during_retry(game):
    game.open(KEY, 42)
    game.sessions[KEY].game = BlackjackGame(100, ["K♠", "9♥"], ["J♣", "7♠"])
    Message.edit_text.side_effect = [limited(), None]
    started, resume = asyncio.Event(), asyncio.Event()

    async def wait(seconds):
        started.set()
        await resume.wait()

    handlers.sleep.side_effect = wait
    task = asyncio.create_task(handlers.play(click("bj:stand"), game))
    try:
        await asyncio.wait_for(started.wait(), timeout=2)
        assert not game.reserve(KEY, 42)
        assert not game.reserve((7, 8), 42)
        with pytest.raises(InvalidMove):
            await game.move(KEY, 42, "stand")
    finally:
        resume.set()
        await task
    game.accounts.update_blackjack_balance.assert_awaited_once_with(7, 7, 100, "win")
    assert "600" in Message.edit_text.await_args.args[0]
    assert game.reserve(KEY, 42)


async def test_stale_button_only_refreshes_unseen_hand(game, monkeypatch):
    def deck(cards):
        cards[:] = ["9♠", "7♣", "K♣", "2♥", "10♥"]

    monkeypatch.setattr("app.services.games.blackjack.engine.random.shuffle", deck)
    game.open(KEY, 42)
    Message.edit_text.side_effect = [limited(90), None]
    await handlers.play(click("bj:stake:100"), game)
    handlers.sleep.assert_not_awaited()
    original = game.sessions[KEY].game.player_hand.copy()
    await handlers.play(click("bj:hit"), game)
    assert game.sessions[KEY].game.player_hand == original
    assert not game.sessions[KEY].needs_refresh
    game.accounts.update_blackjack_balance.assert_not_awaited()


async def test_repeat_hit_from_previous_card_shows_ace_without_drawing_jack(game):
    from app.i18n import languages

    game.open(KEY, 42)
    game.shoes[KEY] = ["5♣"] * 80 + ["J♦", "A♠", "3♥", "5♦", "K♠", "K♠", "2♦"]

    def hit():
        keyboard = Message.edit_text.await_args.kwargs["reply_markup"]
        return keyboard.inline_keyboard[0][0].callback_data

    await handlers.play(click("bj:stake:100"), game)
    await handlers.play(click(hit()), game)
    old = hit()
    await handlers.play(click(old), game)
    deadline = game.sessions[KEY].deadline
    with languages("uk", "ru"):
        for stale in (old, "bj:hit", "bj:stand", "bj:double"):
            await handlers.play(click(stale), game)
            assert game.sessions[KEY].game.player_hand == ["2♦", "K♠", "3♥", "A♠"]
            assert game.sessions[KEY].deadline == deadline
            notice = CallbackQuery.answer.await_args.args[0]
            assert "A♠" in notice and "16" in notice and "Кнопка застаріла" in notice
            assert "A♠" in Message.edit_text.await_args.args[0]
    game.accounts.update_blackjack_balance.assert_not_awaited()
    await handlers.play(click(hit()), game)
    game.accounts.update_blackjack_balance.assert_awaited_once_with(7, 7, -100, "loss")
