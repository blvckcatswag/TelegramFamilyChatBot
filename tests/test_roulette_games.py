import asyncio
import json
from datetime import timedelta
from unittest.mock import AsyncMock, Mock

import pytest
import pytest_asyncio
from aiogram.types import CallbackQuery, Chat, Message, User

from app.db import database
from app.db.repositories import chats, roulette
from app.scheduler.roulette import restore_active_roulettes
from app.services.games.roulette import engine, service
from app.services.games.roulette.handlers import router
from app.utils.helpers import now_kyiv

CHAT = -100


@pytest.mark.parametrize("position", range(1, 7))
def test_each_position_ends_the_round_at_the_expected_shot(position):
    game = {"players": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]}
    engine.start(game)
    assert 1 <= game["bullet_pos"] <= 6
    game["bullet_pos"] = position
    for shot in range(1, position + 1):
        current = engine._current_player(game)
        engine.shoot(game)
        assert game["shot_count"] == shot
        if shot < position:
            assert game["phase"] == "playing"
            assert engine._current_player(game) != current
    assert game["phase"] == "finished"
    assert game["loser_id"] == current["id"]
    with pytest.raises(ValueError):
        engine.shoot(game)


@pytest_asyncio.fixture
async def game(tmp_path, monkeypatch):
    await database.init_db(f"sqlite:///{tmp_path / 'roulette.db'}")
    try:
        await chats.get_or_create_chat(CHAT, "Test", 1)
        bot = AsyncMock()
        bot.send_message.return_value.message_id = 42
        bot.get_chat_member.return_value.status = "administrator"
        monkeypatch.setattr(service, "SHOOT_DELAY", 0)
        monkeypatch.setattr(service, "SOLO_SHOOT_DELAY", 0)
        yield service.RouletteService(bot, Mock())
    finally:
        await database.close_db()


async def load():
    return engine._parse_game(await roulette.get_active_roulette(CHAT))


async def start_two(game):
    await game.enter(CHAT, 1, "A", create=True)
    await game.enter(CHAT, 2, "B", message_id=42)
    await game.collect_timeout(CHAT)
    await roulette.update_active_roulette(CHAT, bullet_pos=3)
    return await load()


@pytest.mark.asyncio
async def test_parallel_join_preserves_every_player_and_starts_once(game):
    await asyncio.gather(*(game.enter(CHAT, n, str(n), create=True) for n in range(1, 7)))
    row = await load()
    assert row["phase"] == "playing"
    assert sorted(p["id"] for p in row["play_order"]) == list(range(1, 7))
    game.bot.send_message.assert_awaited_once()
    game.timers.schedule_roulette_turn.assert_called_once()


@pytest.mark.asyncio
async def test_replacement_message_can_be_used_and_old_message_cannot(game):
    game.bot.send_message.side_effect = [Mock(message_id=42), Mock(message_id=73)]
    game.bot.edit_message_text.side_effect = [RuntimeError("deleted"), True]
    await game.enter(CHAT, 1, "A&B", create=True)
    assert (await load())["msg_id"] == 73
    assert "A&amp;B" in game.bot.send_message.await_args.args[1]
    assert game.bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "roulette:join"
    await game.enter(CHAT, 2, "B", message_id=42)
    assert len((await load())["players"]) == 1
    await game.enter(CHAT, 2, "B", message_id=73)
    assert len((await load())["players"]) == 2


@pytest.mark.asyncio
async def test_double_click_and_old_timeout_cannot_consume_next_turn(game):
    row = await start_two(game)
    player = engine._current_player(row)["id"]
    token = service.timer_token(row)
    turn = engine.turn_id(row)
    await asyncio.gather(game.shoot(CHAT, player, 42, turn),
                         game.shoot(CHAT, player, 42, turn),
                         game.turn_timeout(CHAT, token))
    current = await load()
    assert current["shot_count"] == 1
    assert len(current["play_order"]) == 2
    assert len(current["results"]) == 1


@pytest.mark.asyncio
async def test_stale_click_after_timeout_is_rejected(game):
    row = await start_two(game)
    await game.turn_timeout(CHAT, service.timer_token(row))
    player = engine._current_player(await load())["id"]
    await game.shoot(CHAT, player, 42, engine.turn_id(row))
    assert (await load())["shot_count"] == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("position,loser", [(1, 1), (6, 0)])
async def test_solo_completion_is_recorded_once(game, monkeypatch, position, loser):
    monkeypatch.setattr(engine.random, "randint", lambda *_: position)
    await game.enter(CHAT, 1, "A", create=True)
    await asyncio.gather(game.collect_timeout(CHAT), game.collect_timeout(CHAT))
    assert await roulette.get_active_roulette(CHAT) is None
    db = await database.get_db()
    rows = await db.fetch("SELECT participants, loser_id FROM Roulette")
    assert len(rows) == 1 and rows[0]["loser_id"] == loser
    assert json.loads(rows[0]["participants"]) == [1]
    game.bot.restrict_chat_member.assert_not_awaited()


@pytest.mark.asyncio
async def test_restart_keeps_unexpired_turn_and_skips_expired_turn_once(game):
    row = await start_two(game)
    token = service.timer_token(row)
    await restore_active_roulettes(game, {CHAT: (now_kyiv() + timedelta(seconds=35), token)})
    assert (await load())["play_order"] == row["play_order"]
    assert 0 < game.timers.schedule_roulette_turn.call_args.args[1] <= 35
    expired = {CHAT: (now_kyiv() - timedelta(seconds=1), token)}
    await restore_active_roulettes(game, expired)
    await restore_active_roulettes(game, expired)
    assert len((await load())["play_order"]) == 1


@pytest.mark.asyncio
async def test_restart_can_finish_legacy_game(game):
    await game.enter(CHAT, 1, "A", create=True)
    await roulette.update_active_roulette(CHAT, phase="finished", loser_id=1)
    await restore_active_roulettes(game, {})
    assert await roulette.get_active_roulette(CHAT) is None
    assert not await roulette.complete_round(CHAT, 42, "[1]", 1)
    db = await database.get_db()
    assert await db.fetchval("SELECT COUNT(*) FROM Roulette") == 1


@pytest.mark.asyncio
async def test_menu_and_generated_buttons_through_aiogram(game, monkeypatch):
    answer = AsyncMock()
    monkeypatch.setattr(CallbackQuery, "answer", answer)

    async def click(user_id, data, message_id):
        event = CallbackQuery(
            id="1", chat_instance="group", data=data,
            from_user=User(id=user_id, first_name="Bob", is_bot=False),
            message=Message(message_id=message_id, date=1, chat=Chat(id=CHAT, type="group")),
        )
        await router.propagate_event("callback_query", event, roulette=game)

    await game.enter(CHAT, 1, "Alice", create=True)
    await click(2, "game:roulette", 100)
    await click(2, "roulette:join:42", 42)
    assert answer.await_args.kwargs["show_alert"]
    assert len((await load())["players"]) == 2
    await game.collect_timeout(CHAT)
    await roulette.update_active_roulette(CHAT, bullet_pos=1)
    row = await load()
    user = engine._current_player(row)["id"]
    data = game.bot.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
    await click(user, data, 41)
    assert (await load())["shot_count"] == 0
    await click(user, data, 42)
    assert await roulette.get_active_roulette(CHAT) is None
    await click(user, data, 42)
    db = await database.get_db()
    assert await db.fetchval("SELECT COUNT(*) FROM Roulette WHERE loser_id=$1", user) == 1
