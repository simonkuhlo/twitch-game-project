"""The manager web UI: a FastAPI app on uvicorn, inside the same event loop as the system.

Routes:
- ``/``, ``/settings``                    the pages (plain HTML/JS from ``web/``)
- ``/ws``                                WebSocket: state snapshots, bus messages, log lines
- ``/api/state``                         the current state snapshot
- ``POST /api/system/{start,stop,restart}``
- ``POST /api/services/{name}/{start,stop}``
- ``GET /api/config``, ``GET|PUT /api/config/{section}``  the settings editor

The UI can stop the system and write config files, so it is protected against other web
pages in the same browser: mutating requests need an ``X-Tgame`` header (a page from another
origin can't send one without a CORS preflight, which we never allow), the WebSocket only
accepts connections from its own origin, and the Host header must be a loopback name unless
the manager is bound to another address (against DNS rebinding).
"""

import asyncio
import contextlib
import logging
import socket
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tg_manager.config_editor import (
    ConfigPath,
    ConfigSection,
    SaveRejectedError,
    SectionView,
    StaleVersionError,
)
from tg_manager.manager import Manager, NoSystemError, Update
from tg_runtime import UnknownServiceError

logger = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent / "web"
NO_CACHE = {"Cache-Control": "no-store"}
LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "[::1]", "::1"]
CSRF_HEADER = "x-tgame"


class SaveRequest(BaseModel):
    value: Any
    version: str


def create_app(manager: Manager) -> FastAPI:
    app = FastAPI(title="tgame manager", docs_url=None, redoc_url=None, openapi_url=None)
    loopback = manager.settings.host in LOOPBACK_HOSTS
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOOPBACK_HOSTS if loopback else ["*"])

    @app.middleware("http")
    async def require_header(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in ("GET", "HEAD") and CSRF_HEADER not in request.headers:
            return JSONResponse({"detail": f"missing {CSRF_HEADER} header"}, status_code=403)
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"  # revalidate: updates show at once
        return response

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(WEB_DIR / "index.html", headers=NO_CACHE)

    @app.get("/settings", include_in_schema=False)
    async def settings_page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(WEB_DIR / "settings.html", headers=NO_CACHE)

    @app.get("/api/state")
    async def state() -> Update:  # pyright: ignore[reportUnusedFunction]
        return manager.snapshot()

    @app.post("/api/system/{action}")
    async def system(action: Literal["start", "stop", "restart"]) -> Update:  # pyright: ignore[reportUnusedFunction]
        match action:
            case "start":
                await manager.start_system()
            case "stop":
                await manager.stop_system()
            case "restart":
                await manager.restart_system()
        return manager.snapshot()

    @app.post("/api/services/{name}/{action}")
    async def service(name: str, action: Literal["start", "stop"]) -> Update:  # pyright: ignore[reportUnusedFunction]
        try:
            if action == "start":
                await manager.start_service(name)
            else:
                await manager.stop_service(name)
        except UnknownServiceError:
            raise HTTPException(404, f"No service named {name!r}") from None
        except NoSystemError as error:
            raise HTTPException(409, str(error)) from None
        return manager.snapshot()

    @app.get("/api/config")
    async def sections() -> list[Update]:  # pyright: ignore[reportUnusedFunction]
        return [
            {"key": s.key, "title": s.title, "applies": s.applies}
            for s in manager.sections.values()
        ]

    @app.get("/api/config/{key:path}")
    async def read_section(key: str) -> Update:  # pyright: ignore[reportUnusedFunction]
        return _view_json(manager.editor.view(_section(manager, key)))

    @app.put("/api/config/{key:path}")
    async def save_section(key: str, request: SaveRequest) -> Response:  # pyright: ignore[reportUnusedFunction]
        section = _section(manager, key)
        try:
            changed = manager.editor.save(
                section, request.value, version=request.version, check=manager.check_config
            )
        except StaleVersionError as error:
            return JSONResponse({"message": f"{error}. Reload the section."}, status_code=409)
        except SaveRejectedError as error:
            errors = [{"path": list(path), "message": text} for path, text in error.errors]
            return JSONResponse({"message": str(error), "errors": errors}, status_code=422)
        if changed:
            logger.info("Saved %s: %s", key, ", ".join(_dotted(p) for p in changed))
            manager.config_saved()
        return JSONResponse(
            {"changed": [list(p) for p in changed], **_view_json(manager.editor.view(section))}
        )

    @app.websocket("/ws")
    async def updates(socket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        origin = socket.headers.get("origin")
        if origin is not None and urlsplit(origin).netloc != socket.headers.get("host"):
            await socket.close(code=1008)  # policy violation: another site's page
            return
        await socket.accept()
        queue = manager.listen()
        try:
            await socket.send_json({"type": "history", "entries": manager.history})
            await socket.send_json(manager.snapshot())
            async with _closing_on_disconnect(socket) as closed:
                while not closed.is_set():
                    getting = asyncio.ensure_future(queue.get())
                    waiting = asyncio.ensure_future(closed.wait())
                    done, _ = await asyncio.wait(
                        [getting, waiting], return_when=asyncio.FIRST_COMPLETED
                    )
                    waiting.cancel()
                    if getting in done:
                        await socket.send_json(getting.result())
                    else:
                        getting.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            manager.unlisten(queue)

    app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")
    return app


@contextlib.asynccontextmanager
async def _closing_on_disconnect(socket: WebSocket) -> AsyncGenerator[asyncio.Event]:
    """An event set when the page goes away. Reading is the only way to notice that."""
    closed = asyncio.Event()

    async def read() -> None:
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await socket.receive_text()
        closed.set()

    reader = asyncio.create_task(read())
    try:
        yield closed
    finally:
        reader.cancel()


def _section(manager: Manager, key: str) -> ConfigSection:
    try:
        return manager.sections[key]
    except KeyError:
        raise HTTPException(404, f"No config section {key!r}") from None


def _view_json(view: SectionView) -> Update:
    return {
        "key": view.section.key,
        "title": view.section.title,
        "applies": view.section.applies,
        "file": view.file.as_posix(),
        "schema": view.section.model.model_json_schema(),
        "value": view.value,
        "error": view.error,
        "overrides": [{"path": list(o.path), "source": o.source} for o in view.overrides],
        "secrets": [list(path) for path in view.secrets],
        "version": view.version,
    }


def _dotted(path: ConfigPath) -> str:
    return ".".join(str(part) for part in path)


class _EmbeddedServer(uvicorn.Server):
    """Uvicorn normally installs its own Ctrl+C handling; the CLI owns that instead."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


class WebServer:
    """Runs the UI next to the system. Not a supervised service: it must outlive them."""

    def __init__(self, manager: Manager) -> None:
        self._manager = manager
        self.app = create_app(manager)
        self.bound_port: int | None = None

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        """Bind the port (an OSError if it is taken), serve, and shut down on exit."""
        settings = self._manager.settings
        listener = socket.create_server((settings.host, settings.port))
        self.bound_port = listener.getsockname()[1]
        server = _EmbeddedServer(
            uvicorn.Config(self.app, log_config=None, access_log=False, timeout_graceful_shutdown=3)
        )
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        logger.info("Manager UI at http://%s:%d/", settings.host, self.bound_port)
        try:
            yield
        finally:
            server.should_exit = True
            await serving
            listener.close()
            self.bound_port = None
