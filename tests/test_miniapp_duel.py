"""Подписанный вход, реальные переходы сервиса и SQLite без Telegram."""
import asyncio
import base64
import json
from time import time
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import urlencode

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.db.repositories import blackjack, chats, mutes, users
from app.miniapp import auth, cloud
from app.miniapp.invitations import Invitations, active
from app.miniapp.live import connector
from app.services.games import duel_service
from app.services.games.blackjack.service import BlackjackService

pytestmark = pytest.mark.asyncio
TABLE = "/api/v1/table"
CHAT = -444441
HOST = 555551
RIVAL = 555552
VIEWER = 555553


@pytest_asyncio.fixture
async def game(integration_db, monkeypatch):
    await chats.get_or_create_chat(CHAT)
    await users.get_or_create_user(RIVAL, CHAT, "Rival")
    await blackjack.get_blackjack_profile(CHAT, HOST)
    service = BlackjackService(blackjack, AsyncMock(), escrow=blackjack)
    bot = AsyncMock(id=123)
    bot.send_message.return_value = SimpleNamespace(message_id=10)
    members = {uid: SimpleNamespace(status="member", user=SimpleNamespace(
        id=uid, username="Rival" if uid == RIVAL else "User", is_bot=False,
    )) for uid in [HOST, RIVAL, VIEWER]}
    bot.get_chat_member.side_effect = lambda chat, uid: members[uid]
    duels = duel_service.Duels(bot)
    links = Invitations("test", "fake")
    token = active.set(links)
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(auth, "TELEGRAM_KEY", key.public_key())
    app = cloud.create_app(123, connector(bot, service, links, duels))
    async with TestClient(TestServer(app), headers={"X-Forwarded-Proto": "https"}) as client:
        async def login(uid, ref="", expected=200):
            fields = {"auth_date": int(time()), "user": json.dumps({"id": uid, "first_name": "<User>"})}
            if ref:
                fields["start_param"] = ref
            data = "123:WebAppData\n" + "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
            fields["signature"] = base64.urlsafe_b64encode(key.sign(data.encode())).decode().rstrip("=")
            response = await client.post("/api/v1/session", json={"initData": urlencode(fields)})
            assert response.status == expected
            if expected == 200:
                return {"Authorization": "Bearer " + (await response.json())["token"]}

        try:
            yield client, login, bot, members, duels, links
        finally:
            active.reset(token)
            await duels.close()
            await service.close()


async def read(client, headers):
    response = await client.get(TABLE, headers=headers)
    assert response.status == 200
    return await response.json()


async def move(client, headers, state, action, expected=200, **extra):
    response = await client.post(TABLE + "/actions", headers=headers, json={
        "action": action, "version": state["version"], **extra,
    })
    assert response.status == expected
    if expected in (200, 409, 422):
        return await response.json()


async def test_signed_duel_chat_and_web(game, monkeypatch):
    client, login, bot, members, duels, links = game
    host = await login(HOST)
    rooms = await read(client, host)
    assert "duel" in rooms["actions"]
    args = {"room": rooms["rooms"][0]["key"], "username": "@rival"}
    commands = {"version": rooms["version"], "action": "duel", **args}
    responses = await asyncio.gather(*(
        client.post(TABLE + "/actions", headers=host, json=commands) for _ in range(2)
    ))
    success, conflict = sorted(responses, key=lambda response: response.status)
    assert (success.status, conflict.status) == (200, 409)
    created, duplicate = await success.json(), await conflict.json()
    assert created["mode"] == "duel" and created["role"] == "challenger" and created["actions"] == []
    assert created["challenger_name"] == "<User>" and created == {**duplicate, "now": created["now"]}
    bot.send_message.assert_awaited_once()
    keyboard = bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard
    ref = keyboard[-1][0].url.split("=")[1]
    key = keyboard[0][0].callback_data.split(":")[2]
    for private in (str(CHAT), str(HOST), str(RIVAL), key, ref):
        assert private not in json.dumps({k: v for k, v in created.items() if k not in ("now", "deadline")})
    await chats.get_or_create_chat(CHAT - 1)
    await login(RIVAL, links.link(CHAT - 1, 0, "duel:" + key).split("=")[1], 403)
    viewer = await login(VIEWER, ref)
    watch = await read(client, viewer)
    assert watch["role"] == "viewer" and watch["actions"] == []
    await move(client, viewer, watch, "accept", 422)
    for route in ("/history", "/photo"):
        assert (await client.get(TABLE + route, headers=viewer)).status == 403
    rival = await login(RIVAL, ref)
    assert (await read(client, rival))["actions"] == ["accept", "decline"]
    members[RIVAL].status = "left"
    await move(client, rival, created, "accept", 403)
    members[RIVAL].status = "restricted"
    members[RIVAL].is_member = members[RIVAL].can_send_messages = True
    await move(client, rival, created, "accept", 422)
    members[RIVAL].status = "member"
    monkeypatch.setattr(duel_service.secrets, "choice", lambda pair: pair[0])
    rolling = await move(client, rival, created, "accept")
    assert rolling["phase"] == "rolling" and rolling["winner"] is None
    await move(client, rival, created, "accept", 409)
    monkeypatch.setattr(duel_service, "time", lambda: rolling["deadline"] + 1)
    result = await read(client, rival)
    assert result["actions"] == ["offer", "decline"]
    await duels.act(CHAT, key, RIVAL, "offer", int(result["version"]), message_id=10)
    stale = await move(client, host, result, "agree", 409)
    assert stale["actions"] == ["agree", "decline"]
    second = await move(client, host, stale, "agree")
    assert second["second"] and second["phase"] == "rolling"
    members[RIVAL].status = "administrator"
    monkeypatch.setattr(duel_service, "time", lambda: second["deadline"] + 1)
    end = await read(client, viewer)
    assert end["phase"] == "finished" and end["penalty"] == "fine" and end["multiplier"] == 2
    assert end["actions"] == [] and end["winner"] == "challenger"


async def test_challenge_rechecks_members_and_username(game, monkeypatch):
    client, login, bot, members, *_ = game
    host = await login(HOST)
    rooms = await read(client, host)
    args = {"room": rooms["rooms"][0]["key"], "username": "@rival"}
    for username in (None, "renamed"):
        members[RIVAL].user.username = username
        await move(client, host, rooms, "duel", 422, **args)
    members[RIVAL].user.username = "Rival"
    members[RIVAL].user.is_bot = True
    await move(client, host, rooms, "duel", 422, **args)
    members[RIVAL].user.is_bot = False
    members[HOST].status = "restricted"
    members[HOST].is_member = True
    members[HOST].can_send_messages = False
    await move(client, host, rooms, "duel", 422, **args)
    members[HOST].can_send_messages = True
    await move(client, host, rooms, "duel", 422, **args)
    members[HOST].status = "member"
    monkeypatch.setattr(mutes, "is_user_muted", AsyncMock(side_effect=lambda chat, uid: uid == HOST))
    await move(client, host, rooms, "duel", 422, **args)
    bot.send_message.assert_not_awaited()


async def test_photo_cache_and_media(game):
    client, login, bot, _, duels, links = game
    key = await duels.invite(CHAT, HOST, "A", RIVAL, "B")
    host = await login(HOST, links.link(CHAT, 0, "duel:" + key).split("=")[1])
    bot.get_user_profile_photos.return_value = SimpleNamespace(photos=[["file"]])
    bot.download.side_effect = lambda file, destination: destination.write(b"\xff\xd8\xfftest")
    for _ in range(2):
        response = await client.get(TABLE + "/photo", headers=host)
        assert response.content_type == "image/jpeg" and await response.read() == b"\xff\xd8\xfftest"
    bot.get_user_profile_photos.assert_awaited_once_with(RIVAL, limit=1)
    for path, mime in (("/shot.mp3", "audio/mpeg"), ("/saloon.webp", "image/webp")):
        assert (await client.get(path)).content_type == mime
    assert (await client.get("/index.html")).status == 404
