import asyncio

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer

from app.miniapp.__main__ import create_app
from app.services.games.blackjack import table

URL = "/api/v1/table"
POST = URL + "/actions"
CARDS = ["7♦", "10♥", "8♣", "8♠", "10♣", "6♥", "9♦", "7♣", "3♠", "K♦", "9♥"]


@pytest.fixture
def clock():
    return [100]


@pytest_asyncio.fixture
async def client(monkeypatch, clock):
    monkeypatch.setattr(table, "new_deck", lambda: CARDS[::-1])
    async with TestClient(TestServer(create_app(lambda: clock[0]))) as browser:
        yield browser


async def read(client):
    return await (await client.get(URL)).json()


async def move(client, state, action, expected=200, **params):
    response = await client.post(POST, json={"version": state["version"], "action": action, **params})
    assert response.status == expected
    return await response.json()


@pytest.mark.asyncio
async def test_split_double_and_settle(client):
    lobby = await read(client)
    start = await move(client, lobby, "deal", stake=100)
    assert start["dealer"] == {"cards": ["7♦"], "score": 7}
    assert "deck" not in start and "10♥" not in str(start)
    assert len(start["guests"]) == 2
    split = await move(client, start, "split")
    assert split["balance"] == 4800
    assert [hand["score"] for hand in split["hands"]] == [11, 18]
    doubled = await move(client, split, "double")
    assert doubled["balance"] == 4700 and doubled["active"] == 1
    assert doubled == await read(client)
    result = await move(client, doubled, "stand")
    assert result["phase"] == "result" and result["dealer"]["score"] == 17
    assert [hand["delta"] for hand in result["hands"]] == [200, 100]
    assert result["delta"] == 300 and result["balance"] == 5300
    again = await move(client, result, "repeat")
    assert again["balance"] == 5300 and again["round"] == 2 and "dealer" not in again


@pytest.mark.asyncio
async def test_simultaneous_actions(client):
    start = await move(client, await read(client), "deal", stake=100)
    first, second = await asyncio.gather(*(
        client.post(POST, json={"version": start["version"], "action": "hit"}) for _ in range(2)
    ))
    assert sorted([first.status, second.status]) == [200, 409]
    assert await first.json() == await second.json() == await read(client)
    assert len((await read(client))["hands"][0]["cards"]) == 3


@pytest.mark.asyncio
async def test_overdue_split_hands(client, clock):
    start = await move(client, await read(client), "deal", stake=100)
    split = await move(client, start, "split")
    clock[0] += 60
    result = await move(client, split, "double", 409)
    assert result["phase"] == "result" and result["balance"] == 5000
    assert await read(client) == result


@pytest.mark.asyncio
async def test_limits(client):
    initial = await read(client)
    for invalid in (1, 101, 5002, -2):
        assert await move(client, initial, "deal", 422, stake=invalid) == initial
    start = await move(client, initial, "deal", stake=5000)
    assert start["balance"] == 0 and start["actions"] == ["hit", "stand"]
    for action in ("split", "double", "timeout", "again", "bet"):
        assert await move(client, start, action, 422) == start
    lost = await move(client, start, "stand")
    assert lost["balance"] == 0
    assert (await move(client, lost, "repeat"))["balance"] == 5000


@pytest.mark.asyncio
async def test_natural(client, monkeypatch):
    monkeypatch.setattr(table, "new_deck", lambda: (CARDS[:2] + ["A♦", "J♥"] + CARDS[4:])[::-1])
    result = await move(client, await read(client), "deal", stake=100)
    assert result["phase"] == "result" and result["balance"] == 5150


@pytest.mark.asyncio
async def test_local_contract(client):
    assert "table.js" in await (await client.get("/")).text()
    assert "app.js" in await (await client.get("/demo")).text()
    assert (await client.get("/main.py")).status == 404
    assert (await client.get(URL, headers={"Host": "outside.invalid"})).status == 403
    assert (await client.post(POST, headers={"Origin": "https://outside.invalid"})).status == 403
    assert (await client.post(POST, data="{}")).status == 415
    assert (await client.post(POST, json={"version": "x", "action": "deal", "stake": True})).status == 400
