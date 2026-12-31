import base64
import json
from urllib.parse import urlencode

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.miniapp import auth, cloud

pytestmark = pytest.mark.asyncio
BOT = 9021941749
SESSION = "/api/v1/session"
TABLE = "/api/v1/table"
HTTPS = {"X-Forwarded-Proto": "https"}


@pytest.fixture
def signer(monkeypatch):
    key = Ed25519PrivateKey.generate()
    monkeypatch.setattr(auth, "TELEGRAM_KEY", key.public_key())

    def sign(uid=123, bot=BOT, issued=1000):
        user = json.dumps({"id": uid, "first_name": "Кіт + ♥"}, ensure_ascii=False)
        data = f"{bot}:WebAppData\nauth_date={issued}\nquery_id=abc\nuser={user}"
        signature = base64.urlsafe_b64encode(key.sign(data.encode())).decode().rstrip("=")
        return urlencode({
            "user": user, "signature": signature, "query_id": "abc", "auth_date": issued, "hash": "unused",
        })

    return sign


@pytest_asyncio.fixture
async def client(monkeypatch):
    monkeypatch.setattr(cloud, "time", lambda: 1000)
    async with TestClient(TestServer(cloud.create_app(BOT)), headers=HTTPS) as browser:
        yield browser


async def login(client, raw):
    result = await client.post(SESSION, json={"initData": raw})
    assert result.status == 200
    assert result.headers["Cache-Control"] == "no-store"
    return {"Authorization": "Bearer " + (await result.json())["token"]}


async def test_cloud_shell(client):
    assert (await client.get("/healthz", headers={"X-Forwarded-Proto": "http"})).status == 200
    assert (await client.get("/", headers={"X-Forwarded-Proto": "http"})).status == 403
    page = await client.get("/")
    html = await page.text()
    assert "https://telegram.org/js/telegram-web-app.js" in html
    assert "https://t.me/testlocalfamilybot?startapp" in html
    assert "https://web.telegram.org" in page.headers["Content-Security-Policy"]
    assert "/demo" not in html and (await client.get("/demo")).status == 404
    assert (await client.get("/app.js")).status == 404
    assert (await client.get(TABLE)).status == 401
    assert (await client.post(TABLE + "/actions", json={"action": "deal", "version": "test"})).status == 401


async def test_production_bot_isolation(monkeypatch, signer):
    production = 8500261216
    monkeypatch.setattr(cloud, "time", lambda: 1000)
    async with TestClient(TestServer(cloud.create_app(production)), headers=HTTPS) as browser:
        assert "testlocalfamilybot" not in await (await browser.get("/")).text()
        assert (await browser.post(SESSION, json={"initData": signer()})).status == 401
        await login(browser, signer(bot=production))


async def test_invalid_telegram_data(client, signer):
    for raw in [
        "", "user=bad", signer().replace("abc", "xyz"), signer() + "&user=another",
        signer(bot=123), signer(issued=699), signer(issued=1031), signer(uid=True), signer(uid=-1),
        signer().replace("signature=", "signature=!!!"),
    ]:
        assert (await client.post(SESSION, json={"initData": raw})).status == 401


async def test_isolated_tables_and_session_expiry(client, signer, monkeypatch):
    first = await login(client, signer(1))
    another_tab = await login(client, signer(1))
    second = await login(client, signer(2))
    initial = await (await client.get(TABLE, headers=first)).json()
    command = {"version": initial["version"], "action": "deal", "stake": 100}
    assert (await client.post(TABLE + "/actions", json=command, headers=second)).status == 409
    result = await client.post(TABLE + "/actions", json=command, headers=first)
    assert result.status == 200
    moved = await result.json()
    refreshed = await (await client.get(TABLE, headers=another_tab)).json()
    for key in ("version", "hands", "balance", "phase"):
        assert moved[key] == refreshed[key]
    assert (await client.post(TABLE + "/actions", json=command, headers=first)).status == 409
    assert (await (await client.get(TABLE, headers=second)).json())["phase"] == "lobby"
    history = TABLE + "/history"
    if moved["phase"] == "play":
        finish = {"version": moved["version"], "action": "stand"}
        assert (await client.post(TABLE + "/actions", json=finish, headers=first)).status == 200
    assert (await client.get(history)).status == 401
    assert len((await (await client.get(history, headers=another_tab)).json())["rounds"]) == 1
    assert (await (await client.get(history, headers=second)).json())["rounds"] == []
    expires = cloud.monotonic() + 3601
    monkeypatch.setattr(cloud, "monotonic", lambda: expires)
    assert (await client.get(TABLE, headers=first)).status == 401
    fresh = await login(client, signer(1))
    assert (await (await client.get(TABLE, headers=fresh)).json())["phase"] == "lobby"
    assert (await (await client.get(history, headers=fresh)).json())["rounds"] == []
