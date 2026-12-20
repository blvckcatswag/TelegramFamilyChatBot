import json
import random

import pytest

from app.db import repositories as repo
from app.services.games.roulette.engine import _parse_game

from .sample_data import CHAT_ID, USER_ID_1, USER_ID_2


@pytest.mark.asyncio
async def test_roulette_creation(setup_chat):
    participants = [USER_ID_1, USER_ID_2]
    loser_id = random.choice(participants)
    rid = await repo.create_roulette(CHAT_ID, json.dumps(participants), loser_id)
    assert rid is not None


@pytest.mark.asyncio
async def test_roulette_survival_count(setup_chat):
    participants = [USER_ID_1, USER_ID_2]
    # User 1 loses
    await repo.create_roulette(CHAT_ID, json.dumps(participants), USER_ID_1)
    # User 2 survives
    survived = await repo.get_roulette_survival_count(CHAT_ID, USER_ID_2)
    assert survived == 1
    # User 1 lost
    survived = await repo.get_roulette_survival_count(CHAT_ID, USER_ID_1)
    assert survived == 0


@pytest.mark.asyncio
async def test_roulette_last_time_none(setup_chat):
    last = await repo.get_last_roulette_time(CHAT_ID, USER_ID_1)
    assert last is None


@pytest.mark.asyncio
async def test_roulette_survival_accumulates(setup_chat):
    participants = json.dumps([USER_ID_1, USER_ID_2])
    await repo.create_roulette(CHAT_ID, participants, USER_ID_2)  # игра 1: user2 проиграл
    await repo.create_roulette(CHAT_ID, participants, USER_ID_2)  # игра 2: user2 снова
    survived = await repo.get_roulette_survival_count(CHAT_ID, USER_ID_1)
    assert survived == 2  # user1 выжил оба раза


@pytest.mark.asyncio
async def test_roulette_loser_has_zero_survivals(setup_chat):
    participants = json.dumps([USER_ID_1, USER_ID_2])
    await repo.create_roulette(CHAT_ID, participants, USER_ID_1)
    await repo.create_roulette(CHAT_ID, participants, USER_ID_1)
    assert await repo.get_roulette_survival_count(CHAT_ID, USER_ID_1) == 0
    assert await repo.get_roulette_survival_count(CHAT_ID, USER_ID_2) == 2


@pytest.mark.asyncio
async def test_roulette_last_time_with_many_games(setup_chat):
    """get_last_roulette_time работает c LIMIT 50 и множеством игр."""
    # Создадим 10 игр где USER_ID_2 не участвовал
    for _ in range(10):
        await repo.create_roulette(CHAT_ID, json.dumps([USER_ID_1]), USER_ID_1)

    # USER_ID_2 не участвовал ни в одной
    last = await repo.get_last_roulette_time(CHAT_ID, USER_ID_2)
    assert last is None

    # Теперь USER_ID_2 участвует в новой игре
    await repo.create_roulette(CHAT_ID, json.dumps([USER_ID_1, USER_ID_2]), USER_ID_1)
    last = await repo.get_last_roulette_time(CHAT_ID, USER_ID_2)
    assert last is not None


@pytest.mark.asyncio
async def test_create_active_roulette(setup_chat):
    players = json.dumps([{"id": USER_ID_1, "name": "Alice"}])
    await repo.create_active_roulette(CHAT_ID, 100, players)
    game = await repo.get_active_roulette(CHAT_ID)
    assert game is not None
    assert game["msg_id"] == 100
    assert game["phase"] == "collecting"
    await repo.delete_active_roulette(CHAT_ID)


@pytest.mark.asyncio
async def test_get_active_roulette_none(setup_chat):
    game = await repo.get_active_roulette(CHAT_ID)
    assert game is None


@pytest.mark.asyncio
async def test_update_active_roulette(setup_chat):
    players = json.dumps([{"id": USER_ID_1, "name": "Alice"}])
    await repo.create_active_roulette(CHAT_ID, 100, players)
    await repo.update_active_roulette(CHAT_ID, phase="playing", bullet_pos=3)
    game = await repo.get_active_roulette(CHAT_ID)
    assert game["phase"] == "playing"
    assert game["bullet_pos"] == 3
    await repo.delete_active_roulette(CHAT_ID)


@pytest.mark.asyncio
async def test_delete_active_roulette(setup_chat):
    players = json.dumps([{"id": USER_ID_1, "name": "Alice"}])
    await repo.create_active_roulette(CHAT_ID, 100, players)
    await repo.delete_active_roulette(CHAT_ID)
    assert await repo.get_active_roulette(CHAT_ID) is None


@pytest.mark.asyncio
async def test_update_active_roulette_invalid_field(setup_chat):
    players = json.dumps([{"id": USER_ID_1, "name": "Alice"}])
    await repo.create_active_roulette(CHAT_ID, 100, players)
    with pytest.raises(ValueError, match="Invalid fields"):
        await repo.update_active_roulette(CHAT_ID, hacked_field="oops")
    await repo.delete_active_roulette(CHAT_ID)


@pytest.mark.asyncio
async def test_get_all_active_roulettes(setup_chat):
    chat2 = CHAT_ID + 1
    await repo.get_or_create_chat(chat2, "Chat 2", USER_ID_2)
    p1 = json.dumps([{"id": USER_ID_1, "name": "Alice"}])
    p2 = json.dumps([{"id": USER_ID_2, "name": "Bob"}])
    await repo.create_active_roulette(CHAT_ID, 100, p1)
    await repo.create_active_roulette(chat2, 200, p2)
    all_games = await repo.get_all_active_roulettes()
    assert len(all_games) == 2
    await repo.delete_active_roulette(CHAT_ID)
    await repo.delete_active_roulette(chat2)


@pytest.mark.asyncio
async def test_active_roulette_full_lifecycle(setup_chat):
    """Полный цикл: создание, обновление игроков, переход в playing, удаление."""
    players = [{"id": USER_ID_1, "name": "Alice"}]
    await repo.create_active_roulette(CHAT_ID, 100, json.dumps(players))

    # Добавляем игрока
    players.append({"id": USER_ID_2, "name": "Bob"})
    await repo.update_active_roulette(CHAT_ID, players=json.dumps(players))

    # Переход в playing
    order = players.copy()
    await repo.update_active_roulette(
        CHAT_ID, phase="playing",
        play_order=json.dumps(order),
        bullet_pos=4, shot_count=0, current_idx=0,
    )

    game = await repo.get_active_roulette(CHAT_ID)
    assert game["phase"] == "playing"
    parsed = _parse_game(game)
    assert len(parsed["players"]) == 2
    assert len(parsed["play_order"]) == 2
    assert parsed["bullet_pos"] == 4

    # Выстрел
    await repo.update_active_roulette(CHAT_ID, shot_count=1, current_idx=1)

    # Финиш
    await repo.delete_active_roulette(CHAT_ID)
    assert await repo.get_active_roulette(CHAT_ID) is None
