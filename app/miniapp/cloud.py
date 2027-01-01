"""Отдельный тренировочный сервис для Telegram. Одна реплика за HTTPS-прокси."""
import asyncio
import os
import secrets
from collections.abc import Awaitable, Callable
from time import monotonic, time

from aiohttp import web

from .api import ROOT, Connected, read_body, register_table
from .auth import Launch, verified_launch
from .practice import Practice


class Sessions:
    def __init__(self) -> None:
        self.tokens: dict[str, tuple[int, float, Connected | None]] = {}
        self.games: dict[int, Practice] = {}

    def issue(self, uid: int, connection: Connected | None = None) -> str:
        now = monotonic()
        self.tokens = {k: v for k, v in self.tokens.items() if v[1] > now}
        active = {user for user, _, _ in self.tokens.values()}
        self.games = {k: game for k, game in self.games.items() if k in active}
        own = [token for token, (user, _, _) in self.tokens.items() if user == uid]
        if len(own) >= 32:
            del self.tokens[own[0]]
        if len(self.tokens) >= 2048:
            raise web.HTTPTooManyRequests()
        if connection is None and uid not in self.games:
            self.games[uid] = Practice()
        token = secrets.token_urlsafe(32)
        self.tokens[token] = (uid, now + 3600, connection)
        return token

    def resolve(self, request: web.Request) -> Practice | Connected:
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        session = self.tokens.get(token)
        if scheme != "Bearer" or not session or session[1] <= monotonic():
            raise web.HTTPUnauthorized()
        return session[2] if session[2] is not None else self.games[session[0]]


async def protect(request: web.Request, response: web.StreamResponse) -> None:
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' https://telegram.org; "
        "img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "frame-ancestors https://web.telegram.org https://*.web.telegram.org; "
        "base-uri 'none'; object-src 'none'"
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"


@web.middleware
async def https_only(request: web.Request, handler):
    if request.path != "/healthz" and request.headers.get("X-Forwarded-Proto") != "https":
        raise web.HTTPForbidden()
    return await handler(request)


def create_app(
    bot_id: int,
    connect: Callable[[Launch, Practice | None], Awaitable[tuple[Connected, str]]] | None = None,
) -> web.Application:
    if bot_id <= 0:
        raise ValueError("Укажите TELEGRAM_BOT_ID")
    sessions = Sessions()
    profile_locks = [asyncio.Lock() for _ in range(64)]
    launch = ""
    if bot_id == 9021941749:
        launch = (
            '<a href="https://t.me/testlocalfamilybot?startapp" target="_blank" '
            'rel="noopener noreferrer" data-t="launch"></a>'
        )
    html = (ROOT / "table.html").read_text(encoding="utf-8").replace(
        "<!-- Telegram SDK -->", '<script id="sdk" src="https://telegram.org/js/telegram-web-app.js?65"></script>'
    ).replace("<!-- Test bot launch -->", launch).replace('<a href="/demo" data-t="sandbox"></a>', "")

    if connect:
        duel = (ROOT / "duel.html").read_text(encoding="utf-8")
        html = html.replace("</body>", duel + "</body>")

    async def photo(request: web.Request) -> web.Response:
        connection = sessions.resolve(request)
        if not hasattr(connection, "photo_response"):
            raise web.HTTPForbidden()
        return await connection.photo_response()

    async def media(request: web.Request) -> web.FileResponse:
        path = ROOT.parent / "demo" / "duel" / request.path[1:]
        mime = "audio/mpeg" if path.suffix == ".mp3" else "image/webp"
        return web.FileResponse(path, headers={"Content-Type": mime})

    async def login(request: web.Request) -> web.Response:
        raw = (await read_body(request)).get("initData")
        identity = verified_launch(raw, bot_id, int(time())) if isinstance(raw, str) else None
        if identity is None:
            raise web.HTTPUnauthorized()
        if connect:
            if identity.invitation:
                connection, locale = await connect(identity, None)
                token = sessions.issue(identity.uid, connection)
                return web.json_response({"token": token, "locale": locale})
            async with profile_locks[identity.uid % len(profile_locks)]:
                active = any(uid == identity.uid and expiry > monotonic()
                             for uid, expiry, _ in sessions.tokens.values())
                practice = sessions.games.get(identity.uid) if active else None
                practice = practice or Practice()
                connection, locale = await connect(identity, practice)
                token = sessions.issue(identity.uid, connection)
                sessions.games[identity.uid] = practice
            return web.json_response({"token": token, "locale": locale})
        if identity.invitation:
            raise web.HTTPUnauthorized()
        return web.json_response({"token": sessions.issue(identity.uid)})

    async def health(request: web.Request) -> web.Response:
        return web.Response(text="ok")

    async def index(request: web.Request) -> web.Response:
        return web.Response(text=html, content_type="text/html")

    async def asset(request: web.Request) -> web.FileResponse:
        return web.FileResponse(ROOT / request.path[1:])

    app = web.Application(middlewares=[https_only], client_max_size=16384)
    app.on_response_prepare.append(protect)
    app.router.add_get("/healthz", health)
    app.router.add_get("/", index)
    for path in ("/styles.css", "/dealer.png", "/table.js", "/table.css"):
        app.router.add_get(path, asset)
    if connect:
        for path in ("/duel.js", "/duel.css"):
            app.router.add_get(path, asset)
        for path in ("/saloon.webp", "/target.webp", "/revolver.webp", "/sheriff.webp", "/cock.mp3", "/shot.mp3"):
            app.router.add_get(path, media)
        app.router.add_get("/api/v1/table/photo", photo)
    app.router.add_post("/api/v1/session", login)
    register_table(app, sessions.resolve)
    return app


if __name__ == "__main__":
    web.run_app(create_app(int(os.environ["TELEGRAM_BOT_ID"])), host="0.0.0.0",
                port=int(os.environ.get("PORT", "8080")), access_log=None)
