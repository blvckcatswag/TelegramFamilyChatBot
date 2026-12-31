"""Запуск локального стола командой python -m app.miniapp."""
from collections.abc import Awaitable, Callable
from time import monotonic

from aiohttp import web

from .api import ROOT, register_table
from .practice import Practice


@web.middleware
async def local_only(
    request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]
) -> web.StreamResponse:
    if request.host.partition(":")[0] not in ("127.0.0.1", "localhost"):
        raise web.HTTPForbidden()
    if request.headers.get("Origin", f"http://{request.host}") != f"http://{request.host}":
        raise web.HTTPForbidden()
    response = await handler(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
    return response


def create_app(clock: Callable[[], float] = monotonic) -> web.Application:
    game = Practice()

    async def page(request: web.Request) -> web.FileResponse:
        name = {"/": "table.html", "/demo": "index.html"}.get(request.path, request.path[1:])
        return web.FileResponse(ROOT / name)

    app = web.Application(middlewares=[local_only], client_max_size=1024)
    for path in ("/", "/demo", "/app.js", "/styles.css", "/dealer.png", "/table.js", "/table.css"):
        app.router.add_get(path, page)
    register_table(app, lambda request: game, clock)
    return app


if __name__ == "__main__":
    web.run_app(create_app(), host="127.0.0.1", port=8765, access_log=None)
