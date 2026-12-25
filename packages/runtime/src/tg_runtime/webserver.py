"""Plumbing every web server of the system shares: hardening and running uvicorn in-process.

The manager UI, the player page and the overlay are FastAPI apps on the same event loop as
the rest of the system. They all need the same protections against *other* web pages open in
the streamer's (or a viewer's) browser, which can send requests to ``127.0.0.1`` too:

- **Trusted Host names** (:func:`harden`): while bound to a loopback address, only loopback
  names are accepted in the ``Host`` header, against DNS rebinding (a foreign domain that
  resolves to ``127.0.0.1``), plus names the caller trusts (a tunnel's public name). Bound
  to another address, any name is accepted.
- **A custom header on changes** (:func:`harden`): requests other than ``GET``/``HEAD`` need
  an ``X-Tgame`` header. A page from another origin can't send one without a CORS preflight,
  which we never answer.
- **Same-origin WebSockets** (:func:`accept_same_origin`): browsers don't apply CORS to
  WebSockets, so the ``Origin`` header is checked against ``Host`` by hand.
- **Fresh scripts** (:func:`harden`): static files are revalidated on every load
  (``Cache-Control: no-cache``), so an update reaches open browsers and OBS at once.

:class:`EmbeddedServer` runs an app without uvicorn's own signal handling (the CLI owns
Ctrl+C) and binds the port itself, so "port in use" is a normal ``OSError`` instead of
uvicorn calling ``sys.exit()``. It also accepts the connections itself, because on Windows
asyncio's own servers stop accepting after one dropped connection (:class:`_Uvicorn`).

:func:`mount_kit` serves the shared frontend kit (Preact + htm, ``api()``, ``useSocket``,
small components, the schema form) at ``/static/common/``; see ``kit/kit.js``.
:class:`PageFiles` serves pages whose script gives every view an address of its own.
"""

import asyncio
import contextlib
import logging
import socket
from collections.abc import Awaitable, Callable, Generator, Sequence
from pathlib import Path
from types import TracebackType
from typing import Self, cast
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import Scope

logger = logging.getLogger(__name__)

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]", "::1")
WILDCARD_HOSTS = ("0.0.0.0", "::", "")
"""Bind addresses meaning "every network interface". Nothing can be opened at them."""
CSRF_HEADER = "x-tgame"
NO_STORE = {"Cache-Control": "no-store"}
"""Headers for pages (HTML shells) and swappable assets: never cached."""
STOP_TIMEOUT_S = 3
"""How long a stopping server waits for open connections, unless it sets its own limit."""
ACCEPT_RETRY_S = 0.01
"""Pause after a failed accept, so that a lasting error can't keep the event loop busy."""
ACCEPT_FAILURES_WARN = 100
"""Failed accepts in a row after which it is no longer about single dropped connections."""
KIT_DIR = Path(__file__).parent / "kit"
KIT_URL = "/static/common"


def is_loopback(host: str) -> bool:
    """Whether a bind address (or Host name) is only reachable from this machine."""
    return host in LOOPBACK_HOSTS


def is_wildcard(host: str) -> bool:
    """Whether a bind address means every network interface, so no browser can open it."""
    return host in WILDCARD_HOSTS


def local_url(host: str, port: int) -> str:
    """The URL (ending in ``/``) that opens a server bound to ``host`` on this machine.

    Loopback and wildcard addresses become ``localhost``: always the same name, because login
    cookies belong to one host name. Another address is the only one the server answers on.
    """
    shown = "localhost" if is_loopback(host) or is_wildcard(host) else host
    return f"http://{shown}:{port}/"


def harden(
    app: FastAPI,
    *,
    host: str,
    revalidate: Sequence[str] = ("/static/",),
    trusted_names: Sequence[str] = (),
) -> None:
    """Add the trusted-Host check, the ``X-Tgame`` rule and revalidation of static files.

    ``host`` is the address the app is bound to. Responses under the ``revalidate`` path
    prefixes get ``Cache-Control: no-cache`` unless a route set its own. ``trusted_names`` are
    host names (no port) accepted besides the loopback ones, for a tunnel or reverse proxy on
    this computer that passes on the name the browser asked for.
    """
    prefixes = tuple(revalidate)

    @app.middleware("http")
    async def require_header(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in ("GET", "HEAD") and CSRF_HEADER not in request.headers:
            return JSONResponse({"detail": f"missing {CSRF_HEADER} header"}, status_code=403)
        response = await call_next(request)
        if prefixes and request.url.path.startswith(prefixes):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    # Added last, so it runs first: a foreign Host never reaches the routes.
    allowed = [*LOOPBACK_HOSTS, *trusted_names] if is_loopback(host) else ["*"]
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)


def mount_kit(app: FastAPI) -> None:
    """Serve the shared frontend kit at ``/static/common/``. Call it before mounting the
    app's own ``/static`` folder, which would otherwise answer first."""
    app.mount(KIT_URL, StaticFiles(directory=KIT_DIR), name="kit")


class PageFiles(StaticFiles):
    """A folder with an ``index.html`` that shows a whole tree of addresses by itself.

    An address that names no file answers with ``index.html`` if a page is asked for (the
    browser's address bar, a link), so that it can read the address and show what it means.
    Anything else, e.g. a missing script, stays a ``404``, and so does everything below
    ``api/`` and ``assets/``, which belong to the feature's routes. Since the page is shown at
    any depth, it must name its scripts and styles by absolute URL.
    """

    def __init__(self, directory: Path) -> None:
        super().__init__(directory=directory, html=True)

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            wants_page = "text/html" in Headers(scope=scope).get("accept", "")
            reserved = Path(path).parts[:1] in (("api",), ("assets",))
            if error.status_code != 404 or not wants_page or reserved:
                raise
            return await super().get_response("index.html", scope)


def origin_allowed(websocket: WebSocket) -> bool:
    """A WebSocket from a page of this server (or from a non-browser client without Origin)."""
    origin = websocket.headers.get("origin")
    return origin is None or urlsplit(origin).netloc == websocket.headers.get("host")


async def accept_same_origin(websocket: WebSocket) -> bool:
    """Accept the WebSocket if :func:`origin_allowed`, else close it (1008, policy violation)."""
    if not origin_allowed(websocket):
        await websocket.close(code=1008)
        return False
    await websocket.accept()
    return True


class _Uvicorn(uvicorn.Server):
    """uvicorn without its signal handling, and with an accept loop that survives errors.

    uvicorn accepts through ``loop.create_server()``. On Windows (``ProactorEventLoop``), that
    closes the *listening* socket after any error while accepting, and a client that drops its
    connection at the wrong moment is such an error. uvicorn doesn't notice: it keeps running,
    but nobody can connect any more. ``loop.sock_accept()`` leaves the listening socket open,
    so the port is never given up either, as it would be by opening it again.
    """

    def __init__(self, config: uvicorn.Config, listener: socket.socket) -> None:
        super().__init__(config)
        self._listener = listener
        self._accepting: asyncio.Task[None] | None = None

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield  # the CLI owns Ctrl+C, not uvicorn

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=[])  # everything but listening
        self._listener.setblocking(False)
        self._listener.listen(self.config.backlog)
        self._accepting = asyncio.create_task(self._accept())

    async def shutdown(self, sockets: list[socket.socket] | None = None) -> None:
        if self._accepting is not None:
            self._accepting.cancel()
            await asyncio.wait([self._accepting])
        self._listener.close()
        await super().shutdown(sockets=[])

    async def _accept(self) -> None:
        loop = asyncio.get_running_loop()
        failures = 0
        while True:
            try:
                connection, _ = await loop.sock_accept(self._listener)
            except OSError as error:
                failures += 1
                logger.debug("dropped a connection while accepting it: %s", error)
                if failures == ACCEPT_FAILURES_WARN:
                    logger.warning("can't accept connections, still trying: %s", error)
                await asyncio.sleep(ACCEPT_RETRY_S)
                continue
            failures = 0
            try:
                await loop.connect_accepted_socket(self._protocol, connection)
            except OSError as error:
                logger.debug("lost a connection right after accepting it: %s", error)
                connection.close()

    def _protocol(self) -> asyncio.Protocol:
        """What uvicorn's own ``startup()`` creates for each connection."""
        protocol_class = cast("Callable[..., asyncio.Protocol]", self.config.http_protocol_class)
        return protocol_class(
            config=self.config, server_state=self.server_state, app_state=self.lifespan.state
        )


class EmbeddedServer:
    """Serves an app on the running event loop while the ``async with`` block runs::

        async with EmbeddedServer(app, host="127.0.0.1", port=0) as server:
            print(server.port)  # the bound port, also when 0 asked for any free one
            await server.wait()  # optional: until cancelled

    Entering binds the port (``OSError`` if it is taken); leaving shuts uvicorn down,
    waiting at most ``graceful_timeout`` seconds for open connections, then cancelling their
    requests. There is always a limit: a single unfinished request could block it forever.
    """

    def __init__(
        self, app: FastAPI, *, host: str, port: int, graceful_timeout: int = STOP_TIMEOUT_S
    ) -> None:
        self._app = app
        self._host = host
        self._port = port
        self._graceful_timeout = graceful_timeout
        self._server: _Uvicorn | None = None
        self._task: asyncio.Task[None] | None = None
        self.port: int | None = None
        """The bound port while serving."""

    async def __aenter__(self) -> Self:
        listener = socket.create_server((self._host, self._port))
        self.port = listener.getsockname()[1]
        config = uvicorn.Config(
            self._app,
            log_config=None,  # use our logging setup
            access_log=False,
            timeout_graceful_shutdown=self._graceful_timeout,
        )
        self._server = _Uvicorn(config, listener)
        self._task = asyncio.create_task(self._server.serve())
        return self

    async def wait(self) -> None:
        """Until the server stops by itself (or the caller is cancelled; it keeps running)."""
        assert self._task is not None, "not entered"
        # shield: a cancelled caller must not cancel uvicorn mid-request; __aexit__ stops it.
        await asyncio.shield(self._task)

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        assert self._server is not None, "not entered"
        assert self._task is not None
        self._server.should_exit = True
        await self._task
        self.port = None
