"""The manager web UI: a FastAPI app on uvicorn, inside the same event loop as the system.

Routes (one router module each):

- ``/api/state``, ``POST /api/system/{start,stop,restart}``,
  ``POST /api/services/{name}/{start,stop}``                        (:mod:`.system`)
- ``GET /api/config``, ``GET|PUT /api/config/{section}``              (:mod:`.config`)
- ``/api/setup`` and below: the guided setup                         (:mod:`.setup`)
- ``/ws``: history, state snapshots, bus messages, log lines         (:mod:`.ws`)
- ``/static/common/*``: the shared frontend kit (``tg_runtime``)
- ``/static/*``: the manager's scripts and styles
- every other path: the app shell, which shows the page for the path  (:mod:`.pages`)

Bodies and messages are the models in :mod:`tg_manager.api`; errors are ``ApiError``.

The UI can stop the system and write config files, so it is hardened like every web server
of the system (``tg_runtime.webserver``): the ``X-Tgame`` header on changes, same-origin
WebSockets, trusted Host names (decision #34).
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tg_manager.manager import Manager
from tg_manager.web.config import config_router
from tg_manager.web.errors import install_error_handlers
from tg_manager.web.pages import STATIC_DIR, pages_router
from tg_manager.web.setup import setup_router
from tg_manager.web.system import system_router
from tg_manager.web.ws import ws_router
from tg_runtime import EmbeddedServer, harden, local_url, mount_kit

logger = logging.getLogger(__name__)

__all__ = ["WebServer", "create_app"]


def create_app(manager: Manager) -> FastAPI:
    app = FastAPI(title="tgame manager", docs_url=None, redoc_url=None, openapi_url=None)
    harden(app, host=manager.settings.host)
    install_error_handlers(app)
    app.include_router(system_router(manager))
    app.include_router(config_router(manager))
    app.include_router(setup_router(manager))
    app.include_router(ws_router(manager))
    mount_kit(app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(pages_router())  # last: it answers every other path
    return app


class WebServer:
    """Runs the UI next to the system. Not a supervised service: it must outlive them."""

    def __init__(self, manager: Manager) -> None:
        self._manager = manager
        self.app = create_app(manager)
        self.bound_port: int | None = None

    @asynccontextmanager
    async def running(self) -> AsyncGenerator[None]:
        """Bind the port (an OSError if it is taken), serve, and shut down on exit."""
        settings = self._manager.settings
        server = EmbeddedServer(
            self.app, host=settings.host, port=settings.port, graceful_timeout=3
        )
        async with server:
            self.bound_port = server.port
            logger.info(
                "Manager UI at %s", local_url(settings.host, self.bound_port or settings.port)
            )
            try:
                yield
            finally:
                self.bound_port = None
