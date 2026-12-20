"""The player web page: a FastAPI app the game host serves next to its features.

Routes:
- ``/``                          the page shell: login and the features' pages (``static/``)
- ``/admin``                     the admin area: find a player, edit what features keep of them
- ``/static/*``                  shell scripts, styles and vendored libraries (htm + Preact)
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
- ``/f/<feature>/assets/*``      the feature's assets (images; the overlay's files)
- ``/f/<feature>/*``             the feature's pages (``ctx.web(pages=...)``)

Protections, like the manager UI's: mutating requests need an ``X-Tgame`` header (other
web pages can't send one without a CORS preflight, which we never allow), the Host header
must be a loopback name unless the page is bound to another address (against DNS
rebinding), and the session cookie is ``HttpOnly`` and ``SameSite=Strict``. Admin routes
check the viewer against :class:`~tg_game.web.admins.AdminPolicy` on every request.
"""

import asyncio
import contextlib
import logging
import secrets
import socket
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Generator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit

import httpx2
import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from tg_contracts import Viewer
from tg_game.web.admins import DEV_ID_PREFIX, AdminPolicy
from tg_game.web.sessions import SessionStore
from tg_game.web.settings import WebSettings
from tg_game.web.twitch_login import LoginFailedError, TwitchApp, TwitchLogin
from tg_runtime import (
    AdminContribution,
    CurrentAdmin,
    WebContribution,
    is_admin,
    require_admin,
    viewer_of,
)

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent / "static"
NO_CACHE = {"Cache-Control": "no-store"}
LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "[::1]", "::1"]
CSRF_HEADER = "x-tgame"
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
    loopback = settings.host in LOOPBACK_HOSTS
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOOPBACK_HOSTS if loopback else ["*"])
    pending: dict[str, _PendingDevice] = {}
    pages = [
        PageLink(feature=c.feature, title=c.title, url=f"/f/{c.feature}/")
        for c in contributions
        if c.pages_dir is not None
    ]

    @app.middleware("http")
    async def session_and_header(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if request.method not in ("GET", "HEAD") and CSRF_HEADER not in request.headers:
            return JSONResponse({"detail": f"missing {CSRF_HEADER} header"}, status_code=403)
        token = request.cookies.get(SESSION_COOKIE)
        viewer = await sessions.viewer(token) if token else None
        request.state.viewer = viewer
        request.state.admin = viewer is not None and policy.is_admin(viewer)
        response = await call_next(request)
        if request.url.path.startswith(("/static/", "/f/")):
            response.headers.setdefault("Cache-Control", "no-cache")  # updates show at once
        return response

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
        return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE)

    @app.get("/admin", include_in_schema=False)
    async def admin_page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "admin.html", headers=NO_CACHE)

    @app.get("/login/callback", include_in_schema=False)
    async def callback() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "callback.html", headers=NO_CACHE)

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
            result = await login.poll_device(entry.device_code)
        except LoginFailedError as error:
            del pending[key]
            return DeviceStatus(status="failed", message=str(error))
        if result == "slow_down":
            entry.interval += 5
        if isinstance(result, str):
            entry.next_poll = now + entry.interval
            return DeviceStatus(status="pending")
        del pending[key]
        await log_in(result, response)
        return DeviceStatus(status="done", viewer=result)

    @app.post("/api/login/token")
    async def token_login(body: TokenLogin, request: Request, response: Response) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch()
        expected = request.cookies.get(STATE_COOKIE)
        response.delete_cookie(STATE_COOKIE)
        if expected is None or not secrets.compare_digest(expected, body.state):
            raise HTTPException(400, "This login wasn't started here. Try again.")
        try:
            viewer = await login.viewer_from_token(body.access_token)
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

    for contribution in contributions:
        prefix = f"/f/{contribution.feature}"
        if contribution.router is not None:
            app.include_router(contribution.router, prefix=f"{prefix}/api")
        # Routes match in order: the API and the assets before the pages' catch-all mount.
        if contribution.assets_dir is not None:
            app.mount(f"{prefix}/assets", StaticFiles(directory=contribution.assets_dir))
        if contribution.pages_dir is not None:
            app.mount(prefix, StaticFiles(directory=contribution.pages_dir, html=True))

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


class _EmbeddedServer(uvicorn.Server):
    """Uvicorn normally installs its own Ctrl+C handling; the manager owns that instead."""

    @contextlib.contextmanager
    def capture_signals(self) -> Generator[None]:
        yield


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
            config = uvicorn.Config(
                self.app, host=self.settings.host, log_config=None, access_log=False
            )
            server = _EmbeddedServer(config)
            # Binding ourselves turns "port in use" into a normal OSError (a failed service)
            # instead of uvicorn calling sys.exit(), which would take down the whole process.
            listener = socket.create_server((self.settings.host, self.settings.port))
            self.bound_port = listener.getsockname()[1]
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            self._announce()
            try:
                yield
            finally:
                server.should_exit = True
                await serving
                listener.close()
                self._sessions = None
                await sessions.close()
                self.bound_port = None
                self.app = None

    async def set_broadcaster(self, broadcaster: Viewer) -> None:
        """The broadcaster is an admin; remembered so it still is while Twitch is off."""
        if broadcaster == self.admins.broadcaster:
            return
        self.admins.broadcaster = broadcaster
        logger.info("Broadcaster %s is an admin of the player page", broadcaster.login)
        if self._sessions is not None:
            await self._sessions.set_broadcaster(broadcaster)

    def _announce(self) -> None:
        host = "localhost" if self.settings.host in LOOPBACK_HOSTS else self.settings.host
        logger.info("Player page at http://%s:%d/", host, self.bound_port)
        if self.settings.host not in LOOPBACK_HOSTS:
            logger.warning(
                "The player page is reachable from other devices (host %s); it is plain HTTP",
                self.settings.host,
            )
        if self._twitch.client_id is None:
            logger.warning("Player page: Twitch logins need client_id in config/twitch.toml")
        if self.settings.dev_login:
            logger.warning("Player page: dev login is on; anyone who reaches it can log in")
