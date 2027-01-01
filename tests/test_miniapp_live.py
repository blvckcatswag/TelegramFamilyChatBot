"""Два интерфейса с настоящим сервисом и БД, без внешних запросов."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import pytest_asyncio
from aiogram.exceptions import TelegramBadRequest
from aiohttp.test_utils import TestClient, TestServer

from app.db.repositories import blackjack, chats, settings
from app.miniapp import cloud
from app.miniapp.auth import Launch
from app.miniapp.invitations import Invitations, active
from app.miniapp.live import connector
from app.services.games.blackjack import handlers, table, table_handlers, table_store
from app.services.games.blackjack.service import BlackjackService

pytestmark = pytest.mark.asyncio
CHAT = -123
MID = 52
HOST = 11
SECOND = 12
URL = "/api/v1/table"


@pytest_asyncio.fixture
async def backend(integration_db, monkeypatch):
    await chats.get_or_create_chat(CHAT)
    service = BlackjackService(blackjack, AsyncMock(), escrow=blackjack)
    bot = AsyncMock()
    bot.get_chat_member.return_value = SimpleNamespace(status="member")
    bot.send_message.return_value = SimpleNamespace(message_id=MID + 1)
    links = Invitations("demo_bot", "test-only")
    token = active.set(links)

    def identity(raw, *_):
        uid, invite = raw.split(":")
        return Launch(int(uid), "User" + uid, invite, "uk")

    monkeypatch.setattr(cloud, "verified_launch", identity)
    app = cloud.create_app(123, connector(bot, service, links))
    try:
        async with TestClient(TestServer(app), headers={"X-Forwarded-Proto": "https"}) as client:
            yield client, bot, service
    finally:
        active.reset(token)
        await service.close()


def invite(keyboard):
    url = keyboard.inline_keyboard[-1][0].url
    assert url.startswith("https://t.me/demo_bot?startapp=")
    return url.split("=")[1]


async def login(client, uid, invitation, expected=200):
    response = await client.post("/api/v1/session", json={"initData": f"{uid}:{invitation}"})
    assert response.status == expected
    if expected == 200:
        result = await response.json()
        assert result["locale"] == "uk"
        return {"Authorization": "Bearer " + result["token"]}
    return None


async def read(client, headers, path=URL):
    response = await client.get(path, headers=headers)
    assert response.status == 200
    return await response.json()


async def move(client, headers, state, action, stake=0, expected=200):
    data = {"version": state["version"], "action": action, "stake": stake}
    response = await client.post(URL + "/actions", json=data, headers=headers)
    assert response.status == expected
    return await response.json()


async def chat(backend, uid, data):
    _, bot, service = backend
    event = SimpleNamespace(
        message=SimpleNamespace(chat=SimpleNamespace(id=CHAT), message_id=MID),
        from_user=SimpleNamespace(id=uid, first_name="Chat player"),
        data=data, answer=AsyncMock(),
    )
    await table_handlers.table_click(event, service, bot)


async def test_chat_to_web_and_back(backend, monkeypatch):
    client, bot, service = backend
    cards = ["7♦", "10♥", "8♣", "8♠", "10♣", "6♥", "3♠", "K♦", "9♥"]
    monkeypatch.setattr(table, "new_deck", lambda: cards[::-1])
    service.open((CHAT, HOST), MID, menu_id="test")
    await chat(backend, HOST, "bj:table")
    invitation = invite(bot.edit_message_text.await_args.kwargs["reply_markup"])
    host = await login(client, HOST, invitation)
    other = await login(client, SECOND, invitation)
    lobby = await read(client, host)
    await chat(backend, HOST, f"bt:{lobby['version']}:100")
    first = await read(client, other)
    assert first["players"][0]["stake"] == 100
    ready = await move(client, other, first, "bet", 100)
    assert ready["balance"] == 4900 and "start" not in ready["actions"]
    await move(client, other, ready, "start", expected=422)
    deal = await move(client, host, ready, "start")
    assert deal["dealer"]["cards"] == ["7♦"] and "10♥" not in str(deal)
    assert deal["actions"] == ["hit", "stand", "double", "split"]
    assert (await read(client, other))["actions"] == []
    await chat(backend, HOST, f"bt:{deal['version']}:split")
    split = await read(client, host)
    assert split["balance"] == 4800 and len(split["hands"]) == 2
    await asyncio.gather(
        chat(backend, HOST, f"bt:{split['version']}:double"),
        client.post(URL + "/actions", json={"version": split["version"], "action": "double"}, headers=host),
    )
    second = await read(client, host)
    assert second["balance"] == 4700 and second["active"] == 1
    await move(client, host, split, "double", expected=409)
    await move(client, host, second, "stand")
    turn = await read(client, other)
    assert turn["players"][1]["turn"] and turn["players"][0]["hands"][0]["score"] == 20
    await chat(backend, SECOND, f"bt:{turn['version']}:stand")
    result = await read(client, host)
    assert result["phase"] == "result" and result["balance"] == 5300
    assert result["profile"]["wins"] == 2
    archive = await read(client, host, URL + "/history")
    assert len(archive["rounds"]) == 1
    item = archive["rounds"][0]
    assert item["delta"] == 300 and item["balance"] == 5300 and len(item["players"]) == 2
    assert "uid" not in str(item)
    assert (await read(client, other, URL + "/history"))["rounds"][0]["delta"] == -100
    again = await move(client, host, result, "repeat")
    assert again["phase"] == "lobby"
    assert str((await table_store.lookup(CHAT)).version) == again["version"]


async def test_permissions(backend):
    client, bot, _ = backend
    lobby = await table_store.change(CHAT, MID, 0, "create", HOST)
    await table_handlers.publish(bot, CHAT, lobby)
    code = invite(bot.edit_message_text.await_args.kwargs["reply_markup"])
    await login(client, HOST, "bad", 401)
    host = await login(client, HOST, code)
    await settings.update_setting(CHAT, "games_enabled", False)
    state = await read(client, host)
    assert "bet" not in state["actions"]
    await move(client, host, state, "bet", 100, 422)
    bot.get_chat_member.return_value.status = "left"
    await login(client, SECOND, code, 403)
    assert (await client.get(URL + "/history", headers=host)).status == 403
    response = await client.post(URL + "/actions", headers=host, json={"version": state["version"], "action": "leave"})
    assert response.status == 403


async def test_solo_player_ownership_and_settlement(backend):
    client, _, service = backend
    msg = SimpleNamespace(chat=SimpleNamespace(id=CHAT), message_id=MID)
    callback = SimpleNamespace(message=msg, from_user=SimpleNamespace(id=HOST), answer=AsyncMock())
    with patch.object(handlers, "_display", AsyncMock(return_value=MID)) as display:
        from aiogram.types import CallbackQuery, Chat, Message, User
        menu = CallbackQuery(
            id="1", chat_instance="demo", data="game:blackjack",
            message=Message(chat=Chat(id=CHAT, type="group"), message_id=MID, date=1),
            from_user=User(id=HOST, first_name="Player", is_bot=False),
        )
        await handlers.cmd_blackjack(menu, service)
        code = invite(display.await_args.args[3])
        await login(client, SECOND, code, 401)
        owner = await login(client, HOST, code)
        start = await read(client, owner)
        key = CHAT, HOST
        service.shoes[key] = ["5♣"] * 80 + ["3♦", "10♣", "7♠", "9♣", "8♥"]
        deal = await move(client, owner, start, "deal", 100)
        assert deal["balance"] == 4900 and deal["dealer"]["cards"] == ["7♠"]
        assert "10♣" not in str(deal)
        callback.data = "bj:hit:" + service.sessions[key].game.revision
        await handlers.play(callback, service)
        latest = await read(client, owner)
        assert latest["hands"][0]["score"] == 20
        await move(client, owner, deal, "stand", expected=409)
        result = await move(client, owner, latest, "stand")
        assert result["delta"] == 100 and result["balance"] == 5100
        assert (await read(client, owner, URL + "/history"))["rounds"][0]["hands"][0]["moves"] == ["hit", "stand"]
        next_menu = await move(client, owner, result, "repeat")
        assert next_menu["phase"] == "lobby" and next_menu["version"] != start["version"]
        await move(client, owner, start, "deal", 200, 409)
        assert (await blackjack.get_blackjack_profile(*key))["balance"] == 5100


async def test_room_selection(backend):
    client, bot, _ = backend
    await blackjack.get_blackjack_profile(CHAT, HOST)
    await chats.get_or_create_chat(HOST)
    await blackjack.get_blackjack_profile(HOST, HOST)
    headers = await login(client, HOST, "")
    choice = await read(client, headers)
    assert choice["mode"] == "choose" and len(choice["rooms"]) == 2
    room, private = choice["rooms"]
    assert room["table"] is False and private["table"] is None
    assert room["balance"] == 5000 and not room["solo"]
    assert (await read(client, headers)) == choice
    assert bot.get_chat_member.await_count == 1
    data = {"version": choice["version"], "action": "table", "room": room["key"]}
    for other in ("fake", private["key"]):
        response = await client.post(URL + "/actions", headers=headers, json={**data, "room": other})
        assert response.status == 422
    results = await asyncio.gather(*(
        client.post(URL + "/actions", headers=headers, json=data) for _ in range(2)
    ))
    assert sorted(r.status for r in results) == [200, 409]
    assert (await read(client, headers))["mode"] == "table"
    bot.send_message.assert_awaited_once()
    again = await login(client, HOST, "")
    rooms = await read(client, again)
    assert rooms["rooms"][0]["table"]
    result = await client.post(URL + "/actions", headers=again, json={
        **data, "version": rooms["version"], "room": rooms["rooms"][0]["key"],
    })
    assert result.status == 200 and bot.send_message.await_count == 1
    await chats.set_chat_banned(CHAT, True)
    assert (await client.get(URL, headers=again)).status == 403
    clean = await login(client, HOST, "")
    assert len((await read(client, clean))["rooms"]) == 1


async def test_choose_solo_and_practice(backend):
    client, bot, _ = backend
    await blackjack.get_blackjack_profile(CHAT, HOST)
    for _ in range(2):
        headers = await login(client, HOST, "")
        choice = await read(client, headers)
        data = {"version": choice["version"], "action": "solo", "room": choice["rooms"][0]["key"]}
        result = await client.post(URL + "/actions", headers=headers, json=data)
        assert (await result.json())["mode"] == "solo"
    bot.send_message.assert_awaited_once()
    training = await login(client, SECOND, "")
    empty = await read(client, training)
    assert empty["rooms"] == []
    state = await move(client, training, empty, "practice")
    assert state["phase"] == "lobby" and state["balance"] == 5000
    assert (await read(client, training)) == state


async def test_disabled_room_and_revoked_membership(backend):
    client, bot, _ = backend
    await blackjack.get_blackjack_profile(CHAT, HOST)
    headers = await login(client, HOST, "")
    choice = await read(client, headers)
    data = {"version": choice["version"], "action": "solo", "room": choice["rooms"][0]["key"]}
    await settings.update_setting(CHAT, "games_enabled", False)
    result = await client.post(URL + "/actions", headers=headers, json=data)
    assert result.status == 422
    assert not (await result.json())["rooms"][0]["enabled"]
    await settings.update_setting(CHAT, "games_enabled", True)
    bot.get_chat_member.return_value.status = "left"
    result = await client.post(URL + "/actions", headers=headers, json=data)
    assert result.status == 422 and not (await result.json())["rooms"]
    bot.send_message.assert_not_awaited()


async def test_parallel_profile_sessions_share_practice(backend):
    client, _, _ = backend
    sessions = await asyncio.gather(login(client, HOST, ""), login(client, HOST, ""))
    first, second = [await move(client, h, await read(client, h), "practice") for h in sessions]
    assert first["version"] == second["version"]


@pytest.mark.parametrize("action", ["solo", "table"])
async def test_closed_room_does_not_create_another_game(backend, action):
    client, bot, service = backend
    await blackjack.get_blackjack_profile(CHAT, HOST)
    if action == "solo":
        service.open((CHAT, HOST), MID)
    else:
        lobby = await table_store.change(CHAT, MID, 0, "create", HOST)
    headers = await login(client, HOST, "")
    choice = await read(client, headers)
    assert choice["rooms"][0][action]
    if action == "solo":
        await service.cancel((CHAT, HOST))
    else:
        await table_store.change(CHAT, MID, lobby.version, "leave", HOST)
    data = {"version": choice["version"], "action": action, "room": choice["rooms"][0]["key"]}
    response = await client.post(URL + "/actions", headers=headers, json=data)
    assert response.status == 409
    updated = await response.json()
    assert updated["version"] != choice["version"] and not updated["rooms"][0][action]
    assert (await client.post(URL + "/actions", headers=headers, json=data)).status == 409
    bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("split", [False, True])
async def test_web_moves_after_telegram_message_deleted(backend, split):
    client, bot, service = backend
    key = CHAT, HOST
    await blackjack.get_blackjack_profile(*key)
    headers = await login(client, HOST, "")
    choice = await read(client, headers)
    data = {"version": choice["version"], "action": "solo", "room": choice["rooms"][0]["key"]}
    start = await (await client.post(URL + "/actions", headers=headers, json=data)).json()
    service.shoes[key] = ["3♠"] * 80 + ["10♦", "7♣", "5♣", "5♦"]
    first = await move(client, headers, start, "deal", 100)
    bot.edit_message_text.side_effect = TelegramBadRequest(method=None, message="message to edit not found")
    second = await move(client, headers, first, "split" if split else "hit")
    session = service.sessions[key]
    assert session.needs_refresh
    _, refresh = await service.move_button(key, session.message_id, "hit", 0, session.game.revision)
    assert refresh
    await move(client, headers, first, "hit", expected=409)
    third = await move(client, headers, second, "stand")
    assert third["version"] != second["version"] and third.get("round") is None
    if split:
        assert third["active"] == 1
        third = await move(client, headers, third, "stand")
    assert third["phase"] == "result" and third.get("round") is None
