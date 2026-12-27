import asyncio
import json
import time
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from aiogram.types import CallbackQuery, Message

from app.db import database
from app.db.repositories import blackjack as accounts
from app.db.repositories import blackjack_history as archive
from app.db.repositories import chats
from app.i18n import languages
from app.services.games.blackjack import history, table, table_store
from app.services.games.blackjack.engine import BlackjackGame, Result
from app.services.games.blackjack.history_views import render
from app.services.games.blackjack.receipt import solo_round
from app.services.games.blackjack.service import BlackjackService, InvalidMove

pytestmark = pytest.mark.asyncio
KEY = (-10, 11)


@pytest_asyncio.fixture
async def solo(integration_db):
    service = BlackjackService(accounts, AsyncMock(), escrow=accounts)
    service.open(KEY, 42)
    try:
        yield service
    finally:
        await service.close()


def rig(service, cards):
    service.shoes[KEY] = ["5♣"] * 80 + cards.split()[::-1]


async def test_bust_duplicate_and_failed_save_roll_back(solo, monkeypatch):
    rig(solo, "2♦ K♠ K♠ 5♦ 3♥ A♠ J♦")
    await solo.move(KEY, 42, "stake", 500)
    hand, _, _ = await solo.move(KEY, 42, "hit")
    await solo.move(KEY, 42, "hit")
    _, stale = await solo.move_button(KEY, 42, "hit", 0, hand.revision)
    assert stale and not await archive.read(*KEY)
    with monkeypatch.context() as patch:
        patch.setattr(archive, "record", AsyncMock(side_effect=RuntimeError("history")))
        with pytest.raises(RuntimeError, match="history"):
            await solo.move(KEY, 42, "hit")
    assert await accounts.solo_balance(*KEY, 500) == 5000
    assert (await accounts.get_blackjack_profile(*KEY))["total_games"] == 0
    await solo.move(KEY, 42, "hit")
    with pytest.raises(InvalidMove):
        await solo.move(KEY, 42, "hit")
    page = await archive.read(*KEY)
    assert page.count == 1
    data = page.receipt
    assert data["balance"] == 4500 and data["delta"] == -500
    assert data["dealer"] == ["K♠", "5♦"]
    played = data["players"][0]["hands"][0]
    assert played["moves"] == ["hit", "hit", "hit"]
    assert played["cards"] == ["2♦", "K♠", "3♥", "A♠", "J♦"]
    assert "_deck" not in str(data) and "revision" not in str(data)
    with languages("uk", "ru"):
        text, _ = render(page, 11, 1)
    assert "Перебір" in text and "5000 → 4500" in text
    assert "2♦ K♠ → ще 3♥ → ще A♠ → ще J♦" in text


async def test_split_restore_timeout_and_transfer(solo):
    rig(solo, "8♠ 8♥ 10♣ 7♣ 2♥ 3♦ K♠")
    await solo.move(KEY, 42, "stake", 100)
    await solo.move(KEY, 42, "split")
    await solo.move(KEY, 42, "double")
    await solo.close()
    assert not await archive.read(*KEY)
    assert await accounts.transfer_blackjack_credits(-10, 11, 12, 300)
    db = await database.get_db()
    await db.execute("UPDATE BlackjackSplit SET deadline=0")
    await solo.restore_splits()
    await asyncio.wait_for(solo.sessions[KEY].timer, 3)
    page = await archive.read(*KEY)
    assert page.count == 1 and page.receipt["balance"] == 4800
    first, second = page.receipt["players"][0]["hands"]
    assert first["stake"] == 200 and first["doubled"] and first["delta"] == 200
    assert second["stake"] == 100 and second["moves"] == ["timeout"] and second["delta"] == -100
    text, _ = render(page, 11, 1)
    assert "4700 → 4800" in text and "100 × 2 = 200" in text
    assert "8♠ 2♥ → удвоение K♠" in text and "время вышло" in text


async def test_natural_and_cancel(solo):
    rig(solo, "2♦ 3♣ K♠ Q♠")
    await solo.move(KEY, 42, "stake", 100)
    await solo.cancel(KEY)
    assert not await archive.read(*KEY)
    solo.open(KEY, 43)
    rig(solo, "A♥ 10♣ 5♣ 7♦")
    await solo.move(KEY, 43, "stake", 100)
    page = await archive.read(*KEY)
    assert page.receipt["delta"] == 150 and "3:2" in render(page, 11)[0]


async def play_table(monkeypatch, cards):
    monkeypatch.setattr(table, "new_deck", lambda: cards.split()[::-1])
    t = await table_store.change(-10, 42, 0, "create", 11)
    for user, name in [(12, "Анна & Лев"), (11, "<я>")]:
        t = await table_store.change(-10, 42, t.version, "bet", user, name, 100)
    return await table_store.change(-10, 42, t.version, "start", 11)


async def test_table_single_public_number_and_private_pages(integration_db, monkeypatch):
    t = await play_table(monkeypatch, "10♦ 7♣ 8♠ 8♥ A♣ K♣ 2♠ 3♦ K♣")
    t = await table_store.change(-10, 42, t.version, "split", 12)
    t = await table_store.change(-10, 42, t.version, "double", 12)
    monkeypatch.setattr(table_store, "time", Mock(time=lambda: t.deadline))
    final = await table_store.change(-10, 42, t.version, "timeout")
    await table_store.change(-10, 42, final.version, "replace", replacement_mid=55)
    a, b = await archive.read(-10, 11), await archive.read(-10, 12)
    assert a.count == b.count == 1 and a.id != b.id
    assert a.receipt["balance"] == 5150 and b.receipt["balance"] == 5100
    assert not await archive.read(-10, 12, a.id) and not await archive.read(-20, 11, a.id)
    summary, buttons = render(a, 11)
    assert summary.splitlines()[0] == render(b, 12)[0].splitlines()[0]
    assert "Анна &amp; Лев" in summary and "&lt;я&gt;" in summary
    assert "5100" not in summary
    assert buttons.inline_keyboard[0][0].callback_data == f"bh:11:{a.id}:2"
    text, _ = render(a, 11, 1)
    assert "время вышло" in text and "5100" not in text and "Баланс" not in text
    assert "8♠ 2♠ → удвоение K♣" in text


async def test_table_immediate_result_is_atomic(integration_db, monkeypatch):
    save = archive.record

    async def fail_second(conn, chat, uid, *args):
        if uid == 12:
            raise RuntimeError("rollback")
        return await save(conn, chat, uid, *args)

    with monkeypatch.context() as patch:
        patch.setattr(archive, "record", fail_second)
        with pytest.raises(RuntimeError, match="rollback"):
            await play_table(patch, "10♦ A♣ 8♠ 8♥ A♣ K♣")
    assert not await archive.read(*KEY)
    t = await table_store.lookup(-10)
    assert t.phase == "lobby" and (await accounts.get_blackjack_profile(*KEY))["balance"] == 4900
    monkeypatch.setattr(table, "new_deck", lambda: ["10♦", "A♣", "8♠", "8♥", "A♣", "K♣"][::-1])
    await table_store.change(-10, 42, t.version, "start", 11)
    assert "Два блэкджека" in render(await archive.read(*KEY), 11)[0]
    assert "У дилера блэкджек" in render(await archive.read(-10, 12), 12)[0]


async def test_retention_merge_and_stable_pagination(integration_db, monkeypatch):
    db = await database.get_db()
    start = int(time.time())
    monkeypatch.setattr(archive, "time", Mock(time=lambda: start))
    game = BlackjackGame(100, ["K♠", "A♠"], ["7♣", "4♠"], _deck=[])
    data = solo_round(game, game.payout(Result.NATURAL))
    for chat in (-10, -20):
        await chats.get_or_create_chat(chat)
        async with db.transaction() as conn:
            for _ in range(31):
                await archive.record(conn, chat, 11, data, 5150, 150)
    newest = await archive.read(-10, 11)
    assert newest.position == 1 and newest.count == 30 and newest.newer is None
    prev = await archive.read(-10, 11, newest.older)
    assert prev.position == 2 and prev.newer == newest.id
    oldest_target = await db.fetchval("SELECT min(id) FROM BlackjackHistory WHERE chat_id=-20 AND user_id=11")
    assert (await archive.read(-20, 11, oldest_target)).position == 30
    async with db.transaction() as conn:
        fresh = await archive.record(conn, -10, 11, data, 5300, 150)
    await chats.migrate_chat(-10, -20)
    assert not await archive.read(-10, 11)
    migrated = await archive.read(-20, 11, fresh)
    assert migrated.id == fresh and migrated.receipt["balance"] == 5300
    assert migrated.position == 1 and migrated.count == 30
    assert not await archive.read(-20, 11, oldest_target)
    assert await db.fetchval("SELECT count(*) FROM BlackjackHistory") == 30
    start += 30 * 86400
    assert not await archive.read(-20, 11)
    await archive.cleanup()
    assert await db.fetchval("SELECT count(*) FROM BlackjackHistory") == 0


async def test_history_owns_separate_message(solo, monkeypatch):
    rig(solo, "A♥ 10♣ 5♣ 7♦")
    await solo.move(KEY, 42, "stake", 100)
    solo.open(KEY, 43)
    msg = Message(message_id=43, date=1, chat={"id": -10, "type": "group"},
                  from_user={"id": 11, "first_name": "Тест", "is_bot": False})
    sent, edit, ack = AsyncMock(), AsyncMock(), AsyncMock()
    monkeypatch.setattr(Message, "answer", sent)
    monkeypatch.setattr(Message, "edit_text", edit)
    monkeypatch.setattr(CallbackQuery, "answer", ack)
    cb = CallbackQuery(id="a", from_user=msg.from_user, message=msg, chat_instance="x", data="bj:history")
    await history.open_history(cb)
    edit.assert_not_awaited()
    keyboard = sent.await_args.kwargs["reply_markup"]
    data = keyboard.inline_keyboard[0][0].callback_data
    card = msg.model_copy(update={"message_id": 99, "reply_markup": keyboard})
    other = msg.from_user.model_copy(update={"id": 12})
    await history.navigate(cb.model_copy(update={"from_user": other, "message": card, "data": data}))
    edit.assert_not_awaited()
    assert ack.await_args.kwargs["show_alert"]
    await history.navigate(cb.model_copy(update={"message": card, "data": data}))
    assert "Ход дилера" in edit.await_args.args[0]
    assert solo.sessions[KEY].message_id == 43


async def test_legacy_active_table_has_no_invented_actions(integration_db, monkeypatch):
    t = await play_table(monkeypatch, "10♦ 7♣ 8♠ 8♥ A♣ K♣ 2♠ 3♦ K♣")
    t = await table_store.change(-10, 42, t.version, "split", 12)
    raw = table_store.snapshot(t)
    for player in raw["players"]:
        player.pop("moves")
        if "split" in player:
            player["split"].pop("moves")
    db = await database.get_db()
    await db.execute("UPDATE BlackjackTable SET state=$1 WHERE chat_id=-10", json.dumps(raw))
    old = await table_store.lookup(-10)
    assert table_store.snapshot(old) == raw
    await table_store.displayed(-10, old)
    assert await db.fetchval("SELECT dirty FROM BlackjackTable WHERE chat_id=-10") == 0
    for _ in range(2):
        old = await table_store.change(-10, 42, old.version, "stand", 12)
    page = await archive.read(-10, 12)
    assert "ходы не записаны" in render(page, 12, 1)[0]


async def test_six_split_aces_and_long_names(integration_db, monkeypatch):
    from dataclasses import replace
    from datetime import datetime

    from app.utils.helpers import KYIV_TZ

    cards = ["K♣", "7♣"] + ["A♣", "A♥"] * 6 + ["K♠", "7♦"] * 6
    monkeypatch.setattr(table, "new_deck", lambda: cards[::-1])
    t = await table_store.change(-10, 42, 0, "create", 11)
    for uid in range(11, 17):
        t = await table_store.change(-10, 42, t.version, "bet", uid, "&" * 24, 100)
    t = await table_store.change(-10, 42, t.version, "start", 11)
    for uid in range(11, 17):
        t = await table_store.change(-10, 42, t.version, "split", uid)
    page = await archive.read(-10, 16)
    # Время 23:24 содержит «3:2», но не относится к выплате.
    finished = datetime(2026, 12, 27, 23, 24, tzinfo=KYIV_TZ)
    page = replace(page, finished_at=int(finished.timestamp()))
    assert page.receipt["delta"] == 200
    for seat in range(7):
        with languages("uk", "ru"):
            text, keyboard = render(page, 16, seat)
        assert len(text) < 4096
        assert "23:24" in text
        assert text.count("виплата 1:1 → +100💰") == 2
        assert "&amp;" in text
        assert all(len(b.callback_data.encode()) <= 64 for row in keyboard.inline_keyboard for b in row)
