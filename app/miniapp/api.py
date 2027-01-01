"""Общий HTTP-контракт локальной тренировки и Telegram."""
from collections.abc import Callable
from pathlib import Path
from time import monotonic
from typing import Protocol

from aiohttp import web

from .practice import Practice

ROOT = Path(__file__).resolve().parents[2] / "miniapp"


async def read_body(request: web.Request) -> dict:
    if request.content_type != "application/json":
        raise web.HTTPUnsupportedMediaType()
    try:
        body = await request.json()
    except (ValueError, LookupError, RecursionError):
        raise web.HTTPBadRequest() from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest()
    return body


async def parse_move(request: web.Request) -> dict:
    body = await read_body(request)
    if (
        not isinstance(body.get("action"), str)
        or not isinstance(body.get("version"), str)
        or type(body.get("stake", 0)) is not int
        or not isinstance(body.get("room", ""), str)
        or body.keys() - {"action", "version", "stake", "room", "username"}
        or ("username" in body and body["action"] != "duel")
        or (body["action"] == "duel" and (
            not isinstance(body.get("username"), str) or "room" not in body or "stake" in body
        ))
        or ("room" in body and body["action"] not in ("table", "solo", "duel"))
    ):
        raise web.HTTPBadRequest()
    return body


class Connected(Protocol):
    async def response(self, command: dict | None) -> web.Response: ...
    async def history_response(self) -> web.Response: ...


def practice_response(game: Practice, command: dict | None, now: int) -> web.Response:
    game.expire(now)
    status = 200
    if command:
        if command["version"] != game.version:
            status = 409
        elif not game.move(command["action"], command.get("stake", 0), now):
            status = 422
    return web.json_response(game.view(now), status=status)


def register_table(
    app: web.Application, resolve: Callable[[web.Request], Practice | Connected], clock: Callable[[], float] = monotonic
) -> None:
    async def table(request: web.Request) -> web.Response:
        command = await parse_move(request) if request.method == "POST" else None
        game = resolve(request)
        if not isinstance(game, Practice):
            return await game.response(command)
        now = int(clock())
        return practice_response(game, command, now)

    async def history(request: web.Request) -> web.Response:
        game = resolve(request)
        if not isinstance(game, Practice):
            return await game.history_response()
        game.expire(int(clock()))
        return web.json_response({"rounds": list(game.history)})

    app.router.add_get("/api/v1/table/history", history)
    app.router.add_get("/api/v1/table", table)
    app.router.add_post("/api/v1/table/actions", table)
