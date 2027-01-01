import asyncio
import json
from functools import partial
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from aiogram.types import CallbackQuery, Message

from app.db import database
from app.db.repositories import blackjack as accounts
from app.db.repositories import chats, locales, users
from app.i18n import languages
from app.services.games.blackjack import handlers, table, table_store
from app.services.games.blackjack.engine import BlackjackGame, Result
from app.services.games.blackjack.service import BlackjackService, InvalidMove
from app.services.games.blackjack.table_handlers import render
from app.services.games.blackjack.views import render_round

KEY = (-10, 11)


def test_equal_value_split_and_one_dealer():
    game = BlackjackGame(100, ["K♣", "10♦"], ["8♣", "8♦"], _deck=["2♣", "9♥", "A♣"])
    assert game.play("split", 200) is None
    assert game.split.active == 1 and len(game.dealer_hand) == 2
    assert not game.can_double(299) and game.can_double(300)
    with pytest.raises(ValueError):
        game.play("split", 5000)
    assert game.play("stand", 200) == Result.WIN
    assert game.split.deltas == [100, 100]
    assert game.dealer_hand == ["8♣", "8♦", "2♣"]


def test_split_aces_auto_finish_without_bonus():
    game = BlackjackGame(100, ["A♣", "A♦"], ["10♣", "8♦"], _deck=["7♠", "Q♥"])
    result = game.play("split", 200)
    assert result is Result.WIN
    assert game.payout(result) == 100
    assert game.split.deltas == [100, 0]
    assert not game.can_double(5000)
    assert "ничья" in render_round(game, result, 5100)[0]


@pytest_asyncio.fixture
async def solo(integration_db):
    await chats.get_or_create_chat(KEY[0])
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    service.open(KEY, 42)
    service.shoes[KEY] = ["5♣"] * 80 + ["K♥", "3♠", "6♣", "9♠", "8♣", "10♣", "8♥", "8♦"]
    try:
        yield service
    finally:
        await service.close()


async def profile():
    return await accounts.get_blackjack_profile(*KEY)


@pytest.mark.asyncio
async def test_split_solo_recovery_and_duplicate_double(solo):
    initial = await solo.move(KEY, 42, "stake", 100)
    split_button = render_round(*initial)[1].inline_keyboard[-1][0]
    assert split_button.callback_data == "bj:split:" + initial[0].revision
    first, _, _ = await solo.move(KEY, 42, "split", revision=initial[0].revision)
    assert (await profile())["balance"] == 4800
    assert not await accounts.active_solos()
    with pytest.raises(InvalidMove):
        await solo.cancel(KEY)
    second, _, _ = await solo.move(KEY, 42, "double", revision=first.revision)
    assert second.split.active == 1
    with pytest.raises(InvalidMove):
        await solo.move(KEY, 42, "double", revision=first.revision)
    assert (await profile())["balance"] == 4700
    await solo.resume(KEY, solo.offer(KEY)[0], AsyncMock(return_value=44))
    await solo.close()
    assert await accounts.refund_solo() == 0
    await solo.restore_splits()
    assert solo.sessions[KEY].message_id == 44
    assert 175 <= solo.offer(KEY)[1] <= 180
    game, result, balance = await solo.move(KEY, 44, "double", revision=second.revision)
    assert result is Result.DRAW and game.split.deltas == [200, -200]
    assert balance == 5000
    stats = await profile()
    assert stats["total_games"] == 2 and stats["wins"] == stats["losses"] == 1
    assert stats["draws"] == 0 and not await accounts.active_splits()
    assert "Рука 2" in render_round(game, result, balance)[0]


@pytest.mark.asyncio
async def test_early_timeout_settles_both_hands_after_restart(solo):
    await solo.move(KEY, 42, "stake", 100)
    await solo.move(KEY, 42, "split")
    await solo.close()
    db = await database.get_db()
    await db.execute("UPDATE BlackjackSplit SET deadline=0")
    solo.on_split_timeout = AsyncMock()
    await solo.restore_splits()
    await asyncio.wait_for(solo.sessions[KEY].timer, 2)
    solo.on_split_timeout.assert_awaited_once()
    stats = await profile()
    assert stats["balance"] == 4800 and stats["losses"] == 2
    assert not solo.sessions and not await accounts.active_splits()


@pytest.mark.asyncio
async def test_split_retry_cannot_extend_turn(solo, monkeypatch):
    from app.services.games.blackjack import service

    await solo.move(KEY, 42, "stake", 100)
    await solo.move(KEY, 42, "split")
    await solo.close()
    db = await database.get_db()
    await db.execute("UPDATE BlackjackSplit SET deadline=0")
    retrying, release = asyncio.Event(), asyncio.Event()
    save = accounts.save_split
    attempts = 0

    async def fail_once(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("БД временно недоступна")
        return await save(*args, **kwargs)

    async def sleep(delay):
        if delay > 0:
            retrying.set()
            await release.wait()

    monkeypatch.setattr(service, "sleep", sleep)
    monkeypatch.setattr(accounts, "save_split", fail_once)
    solo.on_split_timeout = AsyncMock()
    await solo.restore_splits()
    session = solo.sessions[KEY]
    deadline = session.deadline
    with pytest.raises(InvalidMove, match="Время"):
        solo.offer(KEY)
    await asyncio.wait_for(retrying.wait(), 2)
    assert session.deadline == deadline
    with pytest.raises(InvalidMove, match="Время"):
        await solo.move(KEY, 42, "double", revision=session.game.revision)
    with pytest.raises(InvalidMove, match="Время"):
        await solo.resume(KEY, session.token, AsyncMock(return_value=44))
    release.set()
    await asyncio.wait_for(session.timer, 2)
    assert attempts == 2
    solo.on_split_timeout.assert_awaited_once()
    final = solo.on_split_timeout.await_args.args[2]
    assert final.split.hands == [["8♦", "9♠"], ["8♥", "6♣"]]
    stats = await profile()
    assert stats["balance"] == 4800 and stats["total_games"] == stats["losses"] == 2
    assert not solo.sessions and not await accounts.active_splits()


@pytest.mark.asyncio
async def test_solo_failed_reservation_and_migration(solo, monkeypatch):
    initial, _, _ = await solo.move(KEY, 42, "stake", 2500)
    save = accounts.save_split

    async def spend(*args, **kwargs):
        assert await accounts.transfer_blackjack_credits(*KEY, 12, 2500)
        return await save(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(accounts, "save_split", spend)
        with pytest.raises(accounts.InsufficientFunds):
            await solo.move(KEY, 42, "split")
    assert not await accounts.active_splits() and solo.sessions[KEY].game is initial
    assert await accounts.transfer_blackjack_credits(-10, 12, 11, 2500)
    await solo.move(KEY, 42, "split")
    await chats.migrate_chat(-10, -20)
    assert not await accounts.active_splits()
    assert (await accounts.get_blackjack_profile(-20, 11))["balance"] == 5000


async def start_table(monkeypatch, cards, stake=100):
    monkeypatch.setattr(table, "new_deck", lambda: cards[::-1])
    t = await table_store.change(-10, 42, 0, "create", 11)
    for user in (11, 12):
        t = await table_store.change(-10, 42, t.version, "bet", user, str(user), stake)
    return await table_store.change(-10, 42, t.version, "start", 11)


@pytest.mark.asyncio
async def test_table_timeout_advances_one_hand(integration_db, monkeypatch):
    t = await start_table(monkeypatch, ["K♣", "8♦", "8♠", "8♥", "J♣", "7♠", "9♥", "6♠", "5♦"])
    assert "split" in str(render(t)[1])
    assert table_store.load(json.dumps(table_store.snapshot(t))) == t
    attempts = await asyncio.gather(
        *(table_store.change(-10, 42, t.version, "split", 11) for _ in range(2)),
        return_exceptions=True,
    )
    assert sum(isinstance(item, InvalidMove) for item in attempts) == 1
    t = await table_store.lookup(-10)
    assert t.turn.uid == 11 and t.turn.stake == 200 and len(t.turn.hands) == 2
    assert (await profile())["balance"] == 4800
    assert not await accounts.active_solos()
    with pytest.raises(InvalidMove):
        await table_store.change(-10, 42, t.version, "split", 11)
    now = t.deadline
    monkeypatch.setattr(table_store.time, "time", lambda: now)
    t = await table_store.change(-10, 42, t.version, "timeout")
    assert t.deadline == now + 30 and t.turn.uid == 11 and t.turn.split.active == 1
    assert "👉 Рука 2" in render(t)[0]
    t = await table_store.change(-10, 42, t.version, "double", 11)
    assert t.turn.uid == 12 and (await profile())["balance"] == 4700
    t = await table_store.change(-10, 42, t.version, "stand", 12)
    assert t.phase == "result" and t.players[0].split.deltas == [-100, 200]
    assert t.totals["11"] == 100 and t.wins["11"] == 1
    assert (await profile())["balance"] == 5100


@pytest.mark.asyncio
@pytest.mark.parametrize("stake", [2500, 2502])
async def test_table_split_immediate_settlement_checks_funding(integration_db, monkeypatch, stake):
    t = await start_table(monkeypatch, ["10♣", "8♦", "A♠", "A♥", "A♣", "Q♠", "K♥", "6♠"], stake)
    if stake > 2500:
        with pytest.raises(InvalidMove, match="Недостаточно"):
            await table_store.change(-10, 42, t.version, "split", 11)
        assert (await table_store.lookup(-10)) == t
        assert (await profile())["balance"] == 5000 - stake
    else:
        t = await table_store.change(-10, 42, t.version, "split", 11)
        assert t.phase == "result" and t.players[0].split.deltas == [2500, -2500]
        stats = await profile()
        assert stats["balance"] == 5000 and stats["total_games"] == 2


@pytest.mark.asyncio
async def test_old_double_button_refreshes_second_hand_without_another_bet(solo, monkeypatch):
    answer, edit = AsyncMock(), AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)
    monkeypatch.setattr(Message, "edit_text", edit)
    message = Message(message_id=42, date=1, chat={"id": KEY[0], "type": "group"})
    user = {"id": KEY[1], "first_name": "Sam", "is_bot": False}

    async def play(data):
        event = CallbackQuery(id="x", chat_instance="test", data=data, from_user=user, message=message)
        await handlers.play(event, solo)
        return edit.await_args.kwargs["reply_markup"].inline_keyboard

    with languages("uk", "ru"):
        buttons = await play("bj:stake:100")
        first = await play(buttons[-1][0].callback_data)
        old = first[1][0].callback_data
        assert old.startswith("bj:double:")
        second = await play(old)
        assert second[1][0].callback_data != old
        snapshot = await accounts.active_splits()
        deadline = solo.sessions[KEY].deadline
        for stale in (old, "bj:double"):
            assert await play(stale) == second
            notice = answer.await_args.args[0]
            assert "застаріла" in notice and "6♣" in notice and "14" in notice
            assert "👉 Рука 2" in edit.await_args.args[0] and "Две руки" in edit.await_args.args[0]
            assert solo.sessions[KEY].deadline == deadline
            assert await accounts.active_splits() == snapshot
            assert (await profile())["balance"] == 4700


@pytest.mark.asyncio
async def test_split_timeout_uses_group_language_after_switch_and_restart(solo):
    await users.get_or_create_user(KEY[1], KEY[0])
    assert await users.assign_owner(*KEY)
    bot = AsyncMock()
    with languages("ru", "ru"):
        await solo.move(KEY, 42, "stake", 100)
        await solo.move(KEY, 42, "split")
        await solo.close()
        assert await locales.set_group(*KEY, "uk")
        db = await database.get_db()
        await db.execute("UPDATE BlackjackSplit SET deadline=0")
        solo.on_split_timeout = partial(handlers.show_split_timeout, bot)
        await solo.restore_splits()
        await asyncio.wait_for(solo.sessions[KEY].timer, 2)
    bot.edit_message_text.assert_awaited_once()
    call = bot.edit_message_text.await_args
    assert all(part in call.args[0] for part in ("Час вийшов", "Дві руки", "Разом", "4800"))
    assert "Зіграти" in call.kwargs["reply_markup"].inline_keyboard[0][0].text


@pytest.mark.asyncio
async def test_split_save_latency_counts_against_move_and_resume_timeout(solo, monkeypatch):
    from app.services.games.blackjack import service

    clock = Mock(wraps=asyncio)
    offset = 0
    loop = asyncio.get_running_loop()
    clock.get_running_loop.return_value = Mock(time=lambda: loop.time() + offset)
    epoch = service.time.time
    monkeypatch.setattr(service, "asyncio", clock)
    monkeypatch.setattr(service, "time", Mock(time=lambda: epoch() + offset))
    save = accounts.save_split

    async def delayed_save(*args, **kwargs):
        nonlocal offset
        result = await save(*args, **kwargs)
        offset += 37
        return result

    monkeypatch.setattr(accounts, "save_split", delayed_save)

    async def check_remaining():
        before = solo.offer(KEY)[1]
        await solo.close()
        await solo.restore_splits()
        after = solo.offer(KEY)[1]
        assert 140 <= before <= 143
        assert before - 1 <= after <= before + 1

    await solo.move(KEY, 42, "stake", 100)
    await solo.move(KEY, 42, "split")
    await check_remaining()
    await solo.resume(KEY, solo.offer(KEY)[0], AsyncMock(return_value=44))
    await check_remaining()
    assert solo.sessions[KEY].message_id == 44
