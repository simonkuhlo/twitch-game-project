"""The player web page: a FastAPI app the game host serves next to its features.


Routes, by the module that has them:

- :mod:`.pages`       ``/``, ``/admin`` and what features add under ``/f/<feature>/``
- :mod:`.login`       ``/login/*``, ``/api/login/*``
- :mod:`.access`      ``/api/session``, ``/api/reach``, ``/api/logout``
- :mod:`.admin_area`  ``/api/admin/*``, ``/f/<feature>/api/admin/*`` (admins only)
- :mod:`.themes`      ``/theme.css``, ``/api/theme``
- ``/static/common/*``: the shared frontend kit (htm + Preact, ``api()``, components)
- ``/static/*``: the page's own scripts and styles

Protections: the shared ones of every web server (``tg_runtime.webserver.harden``: the
``X-Tgame`` header on changes, trusted Host names including ``public_url``'s), plus an
``HttpOnly``, ``SameSite=Strict`` session cookie (``Secure`` at an HTTPS ``public_url``).
"""

import contextlib
import logging
import secrets
from collections.abc import AsyncGenerator, Sequence
from pathlib import Path

import httpx2
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from tg_contracts import Viewer
from tg_game.web.access import Access, session_router
from tg_game.web.admin_area import OnRestart, admin_router
from tg_game.web.admins import AdminPolicy
from tg_game.web.login import OnLogin, login_router
from tg_game.web.operator import OperatorLinks
from tg_game.web.pages import (
    STATIC_DIR,
    add_feature_pages,
    is_admin_page,
    page_links,
    shell_router,
)
from tg_game.web.sessions import SessionStore
from tg_game.web.settings import WebSettings
from tg_game.web.themes import Themes, theme_router
from tg_game.web.twitch_login import TwitchApp, TwitchLogin
from tg_runtime import (
    AdminContribution,
    EmbeddedServer,
    SetupContribution,
    WebContribution,
    harden,
    is_loopback,
    is_wildcard,
    local_url,
    mount_kit,
)

logger = logging.getLogger(__name__)


def create_app(
    settings: WebSettings,
    sessions: SessionStore,
    twitch: TwitchLogin | None,
    contributions: Sequence[WebContribution],
    admin_contributions: Sequence[AdminContribution] = (),
    setups: Sequence[SetupContribution] = (),
    *,
    admins: AdminPolicy | None = None,
    links: OperatorLinks | None = None,
    run_id: str = "",
    on_login: OnLogin | None = None,
    on_restart: OnRestart | None = None,
) -> FastAPI:
    """``links``: the manager's links to the admin area; without them, none works."""
    access = Access(
        settings, sessions, admins if admins is not None else AdminPolicy(settings.admins)
    )
    pages = page_links(contributions)
    app = FastAPI(title="Player page", docs_url=None, redoc_url=None, openapi_url=None)
    app.middleware("http")(access.identify_viewer)
    # Feature pages and assets revalidate too: updates show at once.
    harden(
        app,
        host=settings.host,
        revalidate=("/static/", "/f/"),
        trusted_names=[settings.public_name] if settings.public_name else [],
    )
    app.include_router(shell_router())
    app.include_router(
        login_router(settings, sessions, twitch, access, pages, links=links, on_login=on_login)
    )
    app.include_router(
        session_router(
            settings, sessions, access, pages, twitch_ready=twitch is not None, run_id=run_id
        )
    )
    app.include_router(theme_router(settings, Themes(settings), access.at_public_address))
    # Before the features' own routers, so their path parameters can't swallow /admin/...
    app.include_router(admin_router(admin_contributions, setups, on_restart))
    add_feature_pages(app, contributions, settings.assets_override_dir)
    mount_kit(app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


class PlayerWeb:
    """Serves the player page while the game host runs."""

    def __init__(self, settings: WebSettings, twitch: TwitchApp, *, data_dir: Path) -> None:
        self.settings = settings
        self._twitch = twitch
        self._data_dir = data_dir
        self._sessions: SessionStore | None = None
        self.admins = AdminPolicy(settings.admins)
        self.bound_port: int | None = None
        """The actual port while serving (useful when configured as 0 = any free port)."""
        self.app: FastAPI | None = None
        self.run_id = secrets.token_urlsafe(16)
        """What ``/api/reach`` answers with; tells this page from every other one."""
        self._links = OperatorLinks(seconds=settings.operator_link_seconds)

    @property
    def local_url(self) -> str:
        """Where the streamer opens the page on this computer (ends in ``/``)."""
        return local_url(self.settings.host, self.bound_port or self.settings.port)

    def operator_link(self, page: str = "/admin") -> str:
        """A link that opens ``page`` of the admin area once, on this computer and without a
        login. Give it to nobody but the streamer, and never log it."""
        if not is_admin_page(page):
            raise ValueError(f"{page!r} is not a page of the admin area")
        return f"{self.local_url}login/operator/{self._links.create(page)}"

    def page_url(self, feature: str) -> str:
        """The URL of a feature's page for viewers: ``public_url``, else the local address."""
        public = self.settings.public_url
        base = f"{public}/" if public is not None else self.local_url
        return f"{base}f/{feature}/"

    @contextlib.asynccontextmanager
    async def serving(
        self,
        contributions: Sequence[WebContribution],
        admin_contributions: Sequence[AdminContribution] = (),
        setups: Sequence[SetupContribution] = (),
        *,
        on_login: OnLogin | None = None,
        on_restart: OnRestart | None = None,
    ) -> AsyncGenerator[None]:
        sessions = SessionStore(self._data_dir / "web.sqlite3", days=self.settings.session_days)
        if self.admins.broadcaster is None:
            self.admins.broadcaster = await sessions.broadcaster()
        elif self.admins.broadcaster != await sessions.broadcaster():
            await sessions.set_broadcaster(self.admins.broadcaster)
        self._sessions = sessions
        async with httpx2.AsyncClient(timeout=10) as http:
            twitch = TwitchLogin(self._twitch, http) if self._twitch.client_id else None
            self.app = create_app(
                self.settings,
                sessions,
                twitch,
                contributions,
                admin_contributions,
                setups,
                admins=self.admins,
                links=self._links,
                run_id=self.run_id,
                on_login=on_login,
                on_restart=on_restart,
            )
            server = EmbeddedServer(self.app, host=self.settings.host, port=self.settings.port)
            try:
                async with server:
                    self.bound_port = server.port
                    self._announce()
                    yield
            finally:
                self._sessions = None
                await sessions.close()
                self.bound_port = None
                self.app = None

    async def set_broadcaster(self, broadcaster: Viewer) -> None:
        """The broadcaster is an admin; remembered so it still is while Twitch is off."""
        if broadcaster == self.admins.broadcaster:
            return
        # Remember first, so the broadcaster is never known in memory without being on disk:
        # a stop (cancellation) can reach a write that is still queued for the database thread.
        if self._sessions is not None:
            await self._sessions.set_broadcaster(broadcaster)
        self.admins.broadcaster = broadcaster
        logger.info("Broadcaster %s is an admin of the player page", broadcaster.login)

    def _announce(self) -> None:
        logger.info("Player page at %s", self.local_url)
        if not is_loopback(self.settings.host):
            logger.warning(
                "The player page is reachable from other devices (host %s); it is plain HTTP",
                self.settings.host,
            )
        if is_wildcard(self.settings.host) and self.settings.public_url is None:
            logger.warning(
                "Links to the player page in chat only work on this computer: set public_url in "
                "config/web.toml to the address viewers use"
            )
        if self.settings.internet_host is not None:
            logger.info("Viewers open the player page at %s/", self.settings.public_url)
            if self.settings.login == "device_code":
                logger.warning(
                    'Player page: set login = "redirect" in config/web.toml for the internet; '
                    "strangers can use up the device code logins"
                )
        if self._twitch.client_id is None:
            logger.warning("Player page: Twitch logins need client_id in config/twitch.toml")
        if self.settings.dev_login:
            logger.warning("Player page: dev login is on; anyone who reaches it can log in")
