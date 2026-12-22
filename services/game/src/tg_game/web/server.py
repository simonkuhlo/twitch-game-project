"""The player web page: a FastAPI app the game host serves next to its features.

Routes:
- ``/``                          the page shell: login and the features' pages (``static/``)
- ``/admin``                     the admin area: find a player, edit what features keep of them
- ``/static/common/*``           the shared frontend kit (htm + Preact, ``api()``, components)
- ``/static/*``                  the page's own scripts and styles
- ``/login/callback``            target of the redirect login
- ``/login/twitch``              starts the redirect login
- ``/api/session``               who is logged in, how to log in, which feature pages exist
- ``POST /api/login/device``     start a device code login; ``POST .../{id}`` polls it
- ``POST /api/login/token``      finish a redirect login with the token from the fragment
- ``POST /api/login/dev``        log in without Twitch (``dev_login`` only)
- ``POST /api/logout``
- ``/api/admin/panels``          the features' admin panels (admins only)
- ``/api/admin/players?q=``      find players in every feature (admins only)
- ``/api/admin/tools``           the features' admin tool pages (admins only)
- ``/f/<feature>/api/admin/*``   the feature's admin router (``ctx.admin(router=...)``), admins only
- ``/f/<feature>/api/*``         the feature's API router (``ctx.web(router=...)``)
- ``/f/<feature>/assets/*``      the feature's assets (images; the overlay's files), overrides from
                                 ``assets_override_dir`` first
- ``/f/<feature>/*``             the feature's pages (``ctx.web(pages=...)``)

Protections: the shared ones of every web server (``tg_runtime.webserver.harden``: the
``X-Tgame`` header on changes, trusted Host names), plus an ``HttpOnly``, ``SameSite=Strict``
session cookie. Admin routes check the viewer against
:class:`~tg_game.web.admins.AdminPolicy` on every request.
"""

import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx2
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from tg_contracts import Viewer
from tg_game.web.admins import DEV_ID_PREFIX, AdminPolicy
from tg_game.web.sessions import SessionStore
from tg_game.web.settings import WebSettings
from tg_game.web.twitch_login import (
    DeviceConfirmed,
    LoginFailedError,
    LoginUnavailableError,
    TwitchApp,
    TwitchLogin,
)
from tg_runtime import (
    NO_STORE,
    AdminContribution,
    AssetResolver,
    CurrentAdmin,
    EmbeddedServer,
    WebContribution,
    harden,
    is_admin,
    is_loopback,
    is_wildcard,
    local_url,
    mount_kit,
    require_admin,
    viewer_of,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
SESSION_COOKIE = "tgame_session"
STATE_COOKIE = "tgame_login_state"
MAX_PENDING_LOGINS = 200


class PageLink(BaseModel):
    feature: str
    title: str
    url: str


class SessionInfo(BaseModel):
    viewer: Viewer | None
    login: Literal["device_code", "redirect"]
    twitch_ready: bool
    """False if Twitch logins can't work (no ``client_id`` configured)."""
    dev_login: bool
    pages: list[PageLink]
    admin: bool
    """Whether the viewer may use the admin area (``/admin``)."""


class AdminToolLink(BaseModel):
    feature: str
    key: str
    title: str
    module: str
    """URL of the ES module exporting ``AdminPage``."""


class AdminPanel(BaseModel):
    feature: str
    title: str
    panel: str
    """URL of the ES module exporting ``PlayerPanel``."""


class DeviceStarted(BaseModel):
    id: str
    user_code: str
    verification_uri: str
    expires_in: float
    interval: float


class DeviceStatus(BaseModel):
    status: Literal["pending", "done", "failed"]
    message: str = ""
    viewer: Viewer | None = None


class TokenLogin(BaseModel):
    access_token: str = Field(min_length=1, max_length=200)
    state: str = Field(min_length=1, max_length=200)


class DevLogin(BaseModel):
    name: str = Field(min_length=1, max_length=25, pattern=r"^\w+$")


@dataclass
class _PendingDevice:
    device_code: str
    expires_at: float
    interval: float
    next_poll: float = field(default=0.0)
    access_token: str | None = None
    """Set once the viewer confirmed, until Twitch told us who they are."""


def create_app(
    settings: WebSettings,
    sessions: SessionStore,
    twitch: TwitchLogin | None,
    contributions: Sequence[WebContribution],
    admin_contributions: Sequence[AdminContribution] = (),
    *,
    admins: AdminPolicy | None = None,
) -> FastAPI:
    policy = admins if admins is not None else AdminPolicy(settings.admins)
    app = FastAPI(title="Player page", docs_url=None, redoc_url=None, openapi_url=None)
    pending: dict[str, _PendingDevice] = {}
    pages = [
        PageLink(feature=c.feature, title=c.title, url=f"/f/{c.feature}/")
        for c in contributions
        if c.pages_dir is not None
    ]

    @app.middleware("http")
    async def identify_viewer(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        viewer = await sessions.viewer(token) if token else None
        request.state.viewer = viewer
        request.state.admin = viewer is not None and policy.is_admin(viewer)
        return await call_next(request)

    # Feature pages and assets revalidate too: updates show at once.
    harden(app, host=settings.host, revalidate=("/static/", "/f/"))

    async def log_in(viewer: Viewer, response: Response) -> None:
        token = await sessions.create(viewer)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=settings.session_days * 86400,
            httponly=True,
            samesite="strict",
        )
        logger.info("%s logged in to the player page", viewer.display_name)

    def need_twitch() -> TwitchLogin:
        if twitch is None:
            raise HTTPException(409, "Twitch login isn't set up: client_id is missing")
        return twitch

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "index.html", headers=NO_STORE)

    @app.get("/admin", include_in_schema=False)
    async def admin_page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "admin.html", headers=NO_STORE)

    @app.get("/login/callback", include_in_schema=False)
    async def callback() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "callback.html", headers=NO_STORE)

    @app.get("/login/twitch", include_in_schema=False)
    async def redirect_login(request: Request) -> RedirectResponse:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch()
        target = urlsplit(settings.redirect_url)
        if request.url.netloc != target.netloc:
            # Cookies belong to one host name: start where Twitch will send the viewer back
            # (e.g. localhost instead of 127.0.0.1), or the state check below fails.
            return RedirectResponse(f"{target.scheme}://{target.netloc}/login/twitch")
        state = secrets.token_urlsafe(16)
        response = RedirectResponse(login.authorize_url(settings.redirect_url, state))
        # Lax, not Strict: the browser comes back from twitch.tv. Binds the login to this
        # browser, so nobody can slip their own Twitch account into someone else's page.
        response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite="lax")
        return response

    @app.get("/api/session")
    async def session(request: Request) -> SessionInfo:  # pyright: ignore[reportUnusedFunction]
        return SessionInfo(
            viewer=viewer_of(request),
            login=settings.login,
            twitch_ready=twitch is not None,
            dev_login=settings.dev_login,
            pages=pages,
            admin=is_admin(request),
        )

    @app.post("/api/login/device")
    async def start_device() -> DeviceStarted:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch()
        now = time.monotonic()
        for key in [k for k, p in pending.items() if p.expires_at < now]:
            del pending[key]
        if len(pending) >= MAX_PENDING_LOGINS:
            raise HTTPException(429, "Too many logins in progress; try again in a minute")
        try:
            device = await login.start_device()
        except LoginFailedError as error:
            raise HTTPException(502, str(error)) from None
        key = secrets.token_urlsafe(16)
        pending[key] = _PendingDevice(
            device_code=device.device_code,
            expires_at=now + device.expires_in,
            interval=device.interval,
            next_poll=now + device.interval,
        )
        return DeviceStarted(
            id=key,
            user_code=device.user_code,
            verification_uri=device.verification_uri,
            expires_in=device.expires_in,
            interval=device.interval,
        )

    @app.post("/api/login/device/{key}")
    async def poll_device(key: str, response: Response) -> DeviceStatus:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch()
        entry = pending.get(key)
        now = time.monotonic()
        if entry is None or entry.expires_at < now:
            pending.pop(key, None)
            return DeviceStatus(status="failed", message="The code expired. Start again.")
        if now < entry.next_poll:  # never ask Twitch more often than it allows
            return DeviceStatus(status="pending")
        try:
            if entry.access_token is None:
                result = await login.poll_device(entry.device_code)
                if not isinstance(result, DeviceConfirmed):
                    if result == "slow_down":
                        entry.interval += 5
                    entry.next_poll = now + entry.interval
                    return DeviceStatus(status="pending")
                entry.access_token = result.access_token
            viewer = await login.viewer_from_token(entry.access_token)
        except LoginUnavailableError:
            entry.next_poll = now + entry.interval
            return DeviceStatus(
                status="pending", message="Twitch isn't answering right now. Still trying…"
            )
        except LoginFailedError as error:
            del pending[key]
            return DeviceStatus(status="failed", message=str(error))
        del pending[key]
        await log_in(viewer, response)
        return DeviceStatus(status="done", viewer=viewer)

    @app.post("/api/login/token")
    async def token_login(body: TokenLogin, request: Request, response: Response) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch()
        expected = request.cookies.get(STATE_COOKIE)
        response.delete_cookie(STATE_COOKIE)
        if expected is None or not secrets.compare_digest(expected, body.state):
            raise HTTPException(400, "This login wasn't started here. Try again.")
        try:
            viewer = await login.viewer_from_token(body.access_token)
        except LoginUnavailableError as error:
            await login.revoke(body.access_token)  # the viewer starts over with a new one
            raise HTTPException(502, str(error)) from None
        except LoginFailedError as error:
            raise HTTPException(400, str(error)) from None
        await log_in(viewer, response)
        return viewer

    @app.post("/api/login/dev")
    async def dev_login(body: DevLogin, response: Response) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        if not settings.dev_login:
            raise HTTPException(404)
        viewer = Viewer(
            id=f"{DEV_ID_PREFIX}{body.name}", login=body.name.lower(), display_name=body.name
        )
        await log_in(viewer, response)
        return viewer

    @app.post("/api/logout")
    async def logout(request: Request, response: Response) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            await sessions.delete(token)
        response.delete_cookie(SESSION_COOKIE)
        return {"ok": True}

    panels = [
        AdminPanel(feature=c.feature, title=c.title, panel=c.panel)
        for c in admin_contributions
        if c.panel is not None
    ]
    finders = [c.find_players for c in admin_contributions if c.find_players is not None]
    tools = [
        AdminToolLink(feature=c.feature, key=t.key, title=t.title, module=t.module)
        for c in admin_contributions
        for t in c.tools
    ]

    @app.get("/api/admin/tools")
    async def admin_tools(_: CurrentAdmin) -> list[AdminToolLink]:  # pyright: ignore[reportUnusedFunction]
        return tools

    @app.get("/api/admin/panels")
    async def admin_panels(_: CurrentAdmin) -> list[AdminPanel]:  # pyright: ignore[reportUnusedFunction]
        return panels

    @app.get("/api/admin/players")
    async def find_players(  # pyright: ignore[reportUnusedFunction]
        _: CurrentAdmin,
        q: Annotated[str, Query(max_length=50)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
    ) -> list[Viewer]:
        query = q.strip()
        found = await asyncio.gather(*(find(query, limit) for find in finders))
        return rank_players([v for vs in found for v in vs], query)[:limit]

    # Before the features' own routers, so their path parameters can't swallow /admin/...
    for contribution in admin_contributions:
        if contribution.router is not None:
            app.include_router(
                contribution.router,
                prefix=f"/f/{contribution.feature}/api/admin",
                dependencies=[Depends(require_admin)],
            )

    asset_dirs = {c.feature: c.assets_dir for c in contributions if c.assets_dir is not None}
    served = {c.feature: c.served_folders for c in contributions}
    assets = AssetResolver(asset_dirs, settings.assets_override_dir, served)

    @app.get("/f/{feature}/assets/{path:path}", include_in_schema=False)
    async def feature_asset(feature: str, path: str) -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        file = assets.resolve(feature, path)
        if file is None:
            raise HTTPException(status_code=404)
        return FileResponse(file, headers=NO_STORE)  # overrides show up on next load

    for contribution in contributions:
        prefix = f"/f/{contribution.feature}"
        if contribution.router is not None:
            app.include_router(contribution.router, prefix=f"{prefix}/api")
        # Routes match in order: the API and the assets before the pages' catch-all mount.
        if contribution.pages_dir is not None:
            app.mount(prefix, StaticFiles(directory=contribution.pages_dir, html=True))

    mount_kit(app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def rank_players(players: Sequence[Viewer], query: str) -> list[Viewer]:
    """One entry per id (the first wins), exact login matches first, then logins starting with
    ``query``, then the rest, each by display name."""
    unique = list({v.id: v for v in reversed(players)}.values())
    q = query.lower()

    def rank(viewer: Viewer) -> tuple[int, str]:
        login = viewer.login.lower()
        closeness = 0 if login == q else 1 if login.startswith(q) else 2
        return closeness, viewer.display_name.lower()

    return sorted(unique, key=rank)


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

    @property
    def local_url(self) -> str:
        """Where the streamer opens the page on this computer (ends in ``/``)."""
        return local_url(self.settings.host, self.bound_port or self.settings.port)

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
                admins=self.admins,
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
        if self._twitch.client_id is None:
            logger.warning("Player page: Twitch logins need client_id in config/twitch.toml")
        if self.settings.dev_login:
            logger.warning("Player page: dev login is on; anyone who reaches it can log in")
