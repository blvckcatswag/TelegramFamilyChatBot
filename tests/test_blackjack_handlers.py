from unittest.mock import ANY, AsyncMock

import pytest
from aiogram.types import CallbackQuery, Chat, Message, User

from app.db.repositories import blackjack as accounts, settings
from app.services.games.blackjack.routes import router
from app.services.games.blackjack.loans import Loans
from app.services.games.blackjack.service import BlackjackService

def message(mid=42):
    return Message(
        message_id=mid, date=123456, text="/blackjack", chat=Chat(id=-1, type="group"),
        from_user=User(id=7, first_name="Player", is_bot=False),
    )


def click(data, player=7, mid=42):
    return CallbackQuery(
        id="1", chat_instance="group", data=data, message=message(mid),
        from_user=User(id=player, first_name="Player", is_bot=False),
    )


@pytest.mark.parametrize("entry", ["message", "callback_query"])
@pytest.mark.asyncio
async def test_round_through_real_router(monkeypatch, entry):
    store = AsyncMock()
    store.get_blackjack_profile.return_value = {"balance": 500}
    store.update_blackjack_balance.return_value = 700
    service = BlackjackService(store, AsyncMock())
    monkeypatch.setattr(settings, "get_settings", AsyncMock(return_value={"games_enabled": True}))
    monkeypatch.setattr(Message, "answer", AsyncMock(return_value=message()))
    edit = AsyncMock()
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())

    def fixed_deck(cards):
        cards[:] = ["9♠", "7♣", "K♣", "2♥", "10♥"]

    monkeypatch.setattr("app.services.games.blackjack.engine.random.shuffle", fixed_deck)
    monkeypatch.setattr("app.services.games.blackjack.table_store.lookup", AsyncMock(return_value=None))
    event = message(1) if entry == "message" else click("game:blackjack")
    try:
        await router.propagate_event(entry, event, blackjack=service, bot=AsyncMock())
        await router.propagate_event("callback_query", click("bj:stake:100"), blackjack=service)
        buttons = edit.await_args.kwargs["reply_markup"].inline_keyboard
        double = buttons[1][0].callback_data
        assert double.startswith("bj:double:")
        await router.propagate_event("callback_query", click(double), blackjack=service)
        await router.propagate_event("callback_query", click(double), blackjack=service)
        store.update_blackjack_balance.assert_awaited_once_with(-1, 7, 200, "win")
        assert "700" in edit.await_args.args[0]
        assert not service.sessions
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_loan_requires_original_lender_and_message(monkeypatch):
    loans = Loans()
    bot = AsyncMock()
    bot.send_message.return_value = message(55)
    transfer = AsyncMock(return_value=True)
    monkeypatch.setattr(accounts, "transfer_blackjack_credits", transfer)
    monkeypatch.setattr(Message, "edit_text", AsyncMock())
    monkeypatch.setattr(CallbackQuery, "answer", AsyncMock())

    async def dispatch(event):
        await router.propagate_event("callback_query", event, bot=bot, loans=loans)

    await dispatch(click("bj:borrow_from:8"))
    data = "bj:la:-1:7:8"
    await dispatch(click(data, player=9, mid=55))
    await dispatch(click(data, player=8, mid=54))
    transfer.assert_not_awaited()
    await dispatch(click(data, player=8, mid=55))
    await dispatch(click(data, player=8, mid=55))
    transfer.assert_awaited_once_with(-1, 8, 7, 1000)
    assert not loans.pending



def test_blackjack_win_rate():
    """_win_rate форматируется правильно."""
    from app.services.games.blackjack.views import _win_rate
    assert _win_rate({"total_games": 0, "wins": 0, "losses": 0}) == "W:0 / L:0"
    assert "50%" in _win_rate({"total_games": 10, "wins": 5, "losses": 5})
    assert "100%" in _win_rate({"total_games": 3, "wins": 3, "losses": 0})


def test_blackjack_can_double_requires_2x_stake():
    """Кнопка удвоения не показывается, если баланс < stake * 2."""
    from app.services.games.blackjack.views import _action_kb
    # can_double=True → кнопка есть
    kb = _action_kb(can_double=True, revision="abcd1234abcd1234")
    texts = [btn.text for row in kb.inline_keyboard for btn in row]
    assert any("Удвоить" in t for t in texts)

    # can_double=False → кнопки нет
    kb = _action_kb(can_double=False, revision="abcd1234abcd1234")
    texts = [btn.text for row in kb.inline_keyboard for btn in row]
    assert not any("Удвоить" in t for t in texts)


@pytest.mark.asyncio
async def test_natural_rejected_after_balance_change(monkeypatch):
    store = AsyncMock()
    store.get_blackjack_profile.return_value = {"balance": 100}
    store.settle_solo.side_effect = accounts.InsufficientFunds
    service = BlackjackService(store, AsyncMock(), escrow=store)
    service.open((-1, 7), 42)
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)

    def natural(cards):
        cards[:] = ["7♠", "K♣", "A♣", "10♥"]

    monkeypatch.setattr("app.services.games.blackjack.engine.random.shuffle", natural)
    try:
        await router.propagate_event("callback_query", click("bj:stake:100"), blackjack=service)
        store.settle_solo.assert_awaited_once_with(-1, 7, 100, False, True, 150, "win", ANY, None)
        answer.assert_awaited_once_with("Баланс изменился, попробуй снова.", show_alert=True)
        assert service.sessions[(-1, 7)].game is None
    finally:
        await service.close()
