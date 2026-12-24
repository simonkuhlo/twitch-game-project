"""The player web page: a FastAPI app the game host serves next to its features.

Routes:
- ``/``                          the page shell: login and the features' pages (``static/``)
- ``/admin``, ``/admin/*``       the admin area; the page shows what its address names
- ``/static/common/*``           the shared frontend kit (htm + Preact, ``api()``, components)
- ``/static/*``                  the page's own scripts and styles
- ``/login/twitch?next=``        starts the redirect login; ``next`` is the page to return to
- ``/login/operator/{token}``    a one-time link from the manager: opens the admin area without
                                 a login, on this computer only (:mod:`tg_game.web.operator`)
- ``/login/callback``            where Twitch sends the browser back; logs in, goes to ``next``
- ``/api/session``               who is logged in, how to log in, which feature pages exist
- ``/api/reach``                 which run of the game answers, and how it sees the request
- ``POST /api/login/device``     start a device code login; ``POST .../{id}`` polls it
- ``POST /api/login/dev``        log in without Twitch (``dev_login`` only)
- ``POST /api/logout``
- ``/api/admin/menu``            the features' admin pages, tools, tabs and setups (admins only)
- ``POST /api/admin/restart``    restart the whole system to apply saved changes (admins only)
- ``/api/admin/players?q=&sort=``  players of every feature with their columns (admins only)
- ``/api/admin/players/{id}``    one player (admins only)
- ``/f/<feature>/api/admin/*``   the feature's admin router (``ctx.admin(router=...)``), admins only
- ``/f/<feature>/api/*``         the feature's API router (``ctx.web(router=...)``)
- ``/f/<feature>/assets/*``      the feature's assets (images; the overlay's files), overrides from
                                 ``assets_override_dir`` first
- ``/f/<feature>/*``             the feature's pages (``ctx.web(pages=...)``); addresses that
                                 name no file show its ``index.html``

Protections: the shared ones of every web server (``tg_runtime.webserver.harden``: the
``X-Tgame`` header on changes, trusted Host names including ``public_url``'s), plus an
``HttpOnly``, ``SameSite=Strict`` session cookie (``Secure`` at an HTTPS ``public_url``).
Only the configured login method answers. Requests from the internet are never an admin's
unless ``admin_from_internet`` is on. Admin routes check the viewer against
:class:`~tg_game.web.admins.AdminPolicy` on every request.
"""

import asyncio
import contextlib
import logging
import re
import secrets
import time
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

import httpx2
from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from tg_contracts import Viewer
from tg_game.web.admins import DEV_ID_PREFIX, AdminPolicy
from tg_game.web.operator import OPERATOR_COOKIE, OperatorLinks, on_this_computer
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
    OPERATOR,
    Admin,
    AdminContribution,
    AdminModule,
    AssetResolver,
    CurrentAdmin,
    EmbeddedServer,
    PageFiles,
    PlayerRow,
    SetupContribution,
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
LOGIN_COOKIE = "tgame_login"
"""The redirect login under way: ``<state>.<PKCE verifier>.<page to return to>``."""
MAX_PENDING_LOGINS = 200
BELOW_PAGE = re.compile(r"(/(?!\.{1,2}(/|$))[\w.~%-]+)+")
"""What may follow a page's address if a login returns there: segments as the pages encode them."""


def is_admin_page(page: str) -> bool:
    """Whether ``page`` is an address of the admin area, without a query."""
    return page == "/admin" or (
        page.startswith("/admin/") and BELOW_PAGE.fullmatch(page, len("/admin")) is not None
    )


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
    """Whether the admin area (``/admin``) may be used."""
    operator: bool
    """Whether that is because of a link from the manager, whoever is logged in as a player."""


class Reach(BaseModel):
    """Lets the manager check a public address: does it lead to this game, and what is open?"""

    run: str
    """Random and different every time the page is built, so another game can't be mistaken
    for this one."""
    admin_open: bool
    """Whether admins could use the admin area from where the request comes from."""


type OnLogin = Callable[[Viewer, bool], Awaitable[None]]
"""Called after a login with the viewer and whether it was at the internet address."""


type OnRestart = Callable[[str], Awaitable[None]]
"""Called with the login of the admin who wants to restart the system."""


class AdminEntry(BaseModel):
    """One :class:`~tg_runtime.AdminModule`, as the admin page needs it."""

    feature: str
    feature_title: str
    key: str
    title: str
    module: str


class AdminMenu(BaseModel):
    pages: list[AdminEntry]
    tools: list[AdminEntry]
    tabs: list[AdminEntry]
    """Shown for each player."""
    setups: list[SetupEntry]


class SetupEntry(BaseModel):
    """One feature's guided setup, at ``/admin/setup/<feature>``."""

    feature: str
    title: str
    module: str
    ready: bool


class PlayerColumn(BaseModel):
    key: str
    """``<feature>/<column>``: the key in :attr:`PlayerListEntry.values` and for sorting."""
    title: str


class PlayerListEntry(Viewer):
    values: dict[str, str | int | float]


class PlayerList(BaseModel):
    columns: list[PlayerColumn]
    players: list[PlayerListEntry]
    total: int
    """How many players match, shown or not."""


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
    setups: Sequence[SetupContribution] = (),
    *,
    admins: AdminPolicy | None = None,
    links: OperatorLinks | None = None,
    run_id: str = "",
    on_login: OnLogin | None = None,
    on_restart: OnRestart | None = None,
) -> FastAPI:
    """``links``: the manager's links to the admin area; without them, none works."""
    policy = admins if admins is not None else AdminPolicy(settings.admins)
    app = FastAPI(title="Player page", docs_url=None, redoc_url=None, openapi_url=None)
    pending: dict[str, _PendingDevice] = {}
    pages = [
        PageLink(feature=c.feature, title=c.title, url=f"/f/{c.feature}/")
        for c in contributions
        if c.pages_dir is not None
    ]

    # Where a login may lead; anything else would make the login an open redirect.
    destinations = ("/admin", *(p.url.rstrip("/") for p in pages))

    def may_return_to(page: str) -> bool:
        if page in {"/", "/admin", *(p.url for p in pages)}:
            return True
        return any(
            page.startswith(start) and BELOW_PAGE.fullmatch(page, len(start)) is not None
            for start in destinations
        )

    def at_public_address(request: Request) -> bool:
        return request.headers.get("host", "").lower() == settings.internet_host

    def from_internet(request: Request) -> bool:
        # Tunnels and proxies add X-Forwarded-For, whatever Host they pass on.
        return at_public_address(request) or "x-forwarded-for" in request.headers

    def admin_open(request: Request) -> bool:
        return settings.admin_from_internet or not from_internet(request)

    @app.middleware("http")
    async def identify_viewer(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        token = request.cookies.get(SESSION_COOKIE)
        viewer = await sessions.viewer(token) if token else None
        request.state.viewer = viewer
        request.state.admin = await admin_of(request, viewer)
        return await call_next(request)

    async def admin_of(request: Request, viewer: Viewer | None) -> Admin | None:
        if viewer is not None and admin_open(request) and policy.is_admin(viewer):
            return Admin(login=viewer.login, viewer=viewer)
        token = request.cookies.get(OPERATOR_COOKIE)
        if token and operator_allowed(request) and await sessions.is_operator(token):
            return Admin(login=OPERATOR)
        return None

    def operator_allowed(request: Request) -> bool:
        return on_this_computer(request) and not from_internet(request)

    # Feature pages and assets revalidate too: updates show at once.
    harden(
        app,
        host=settings.host,
        revalidate=("/static/", "/f/"),
        trusted_names=[settings.public_name] if settings.public_name else [],
    )

    async def log_in(viewer: Viewer, request: Request, response: Response) -> None:
        token = await sessions.create(viewer)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=settings.session_days * 86400,
            httponly=True,
            samesite="strict",
            secure=at_public_address(request),
        )
        logger.info("%s logged in to the player page", viewer.display_name)
        if on_login is not None:
            await on_login(viewer, at_public_address(request))

    def need_twitch(method: Literal["device_code", "redirect"]) -> TwitchLogin:
        if settings.login != method:
            raise HTTPException(404)
        if twitch is None:
            raise HTTPException(409, "Twitch login isn't set up: client_id is missing")
        return twitch

    @app.get("/", include_in_schema=False)
    async def page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "index.html", headers=NO_STORE)

    @app.get("/admin/{path:path}", include_in_schema=False)
    @app.get("/admin", include_in_schema=False)
    async def admin_page() -> FileResponse:  # pyright: ignore[reportUnusedFunction]
        return FileResponse(STATIC_DIR / "admin.html", headers=NO_STORE)

    def login_origin(request: Request) -> str:
        """The address a redirect login runs at: Twitch must send the browser back to where
        it started, because cookies belong to one host name."""
        if at_public_address(request):
            return f"https://{settings.internet_host}"
        # The only plain HTTP host Twitch redirects to is localhost.
        return f"http://localhost:{request.url.port or 80}"

    @app.get("/login/twitch", include_in_schema=False)
    async def redirect_login(request: Request, next: str = "/") -> RedirectResponse:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch("redirect")
        page = next if may_return_to(next) else "/"
        origin = login_origin(request)
        if request.headers.get("host", "").lower() != urlsplit(origin).netloc:
            return RedirectResponse(f"{origin}/login/twitch?{urlencode({'next': page})}")
        state, verifier = secrets.token_urlsafe(16), secrets.token_urlsafe(48)
        response = RedirectResponse(
            login.authorize_url(f"{origin}/login/callback", state, verifier), headers=NO_STORE
        )
        # Lax, not Strict: the browser comes back from twitch.tv. Binds the login to this
        # browser, so nobody can slip their own Twitch account into someone else's page.
        response.set_cookie(
            LOGIN_COOKIE,
            f"{state}.{verifier}.{page}",
            max_age=600,
            httponly=True,
            samesite="lax",
            secure=at_public_address(request),
        )
        return response

    @app.get("/login/operator/{token}", include_in_schema=False)
    async def operator_login(token: str, request: Request) -> RedirectResponse:  # pyright: ignore[reportUnusedFunction]
        # Used up even if it is refused: then it got into the wrong hands.
        page = links.use(token) if links is not None else None
        if not operator_allowed(request):
            logger.warning("Refused a link to the admin area: not opened on this computer")
            raise HTTPException(403, "This link only works on the computer the game runs on.")
        if page is None:
            return RedirectResponse("/admin?login=link", status_code=303, headers=NO_STORE)
        seconds = settings.operator_hours * 3600
        response = RedirectResponse(page, status_code=303, headers=NO_STORE)
        response.set_cookie(
            OPERATOR_COOKIE,
            await sessions.create_operator(seconds=seconds),
            max_age=seconds,
            httponly=True,
            samesite="strict",
        )
        logger.info("The admin area was opened from the manager")
        return response

    @app.get("/login/callback", include_in_schema=False)
    async def callback(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        code: Annotated[str, Query(max_length=200)] = "",
        state: Annotated[str, Query(max_length=200)] = "",
    ) -> RedirectResponse:
        login = need_twitch("redirect")
        cookie = request.cookies.get(LOGIN_COOKIE, "").split(".", 2)
        expected, verifier, page = cookie if len(cookie) == 3 else ("", "", "/")
        if not may_return_to(page):
            page = "/"

        def back(problem: str | None = None) -> RedirectResponse:
            # The page turns the problem into a text (static/player.js). 303: always a GET.
            target = page if problem is None else f"{page}?{urlencode({'login': problem})}"
            response = RedirectResponse(target, status_code=303, headers=NO_STORE)
            response.delete_cookie(LOGIN_COOKIE)
            return response

        if not expected or not secrets.compare_digest(expected.encode(), state.encode()):
            return back("expired")
        if not code:
            return back("declined")
        try:
            token = await login.token_from_code(
                code, verifier, f"{login_origin(request)}/login/callback"
            )
            try:
                viewer = await login.viewer_from_token(token)
            except LoginUnavailableError:
                await login.revoke(token)  # the viewer starts over with a new one
                raise
        except LoginUnavailableError:
            return back("unavailable")
        except LoginFailedError as error:
            logger.warning("Player login failed: %s", error)
            return back("failed")
        response = back()
        await log_in(viewer, request, response)
        return response

    @app.get("/api/session")
    async def session(request: Request) -> SessionInfo:  # pyright: ignore[reportUnusedFunction]
        admin = require_admin(request) if is_admin(request) else None
        return SessionInfo(
            viewer=viewer_of(request),
            login=settings.login,
            twitch_ready=twitch is not None,
            dev_login=settings.dev_login,
            pages=pages,
            admin=admin is not None,
            operator=admin is not None and admin.viewer is None,
        )

    @app.get("/api/reach")
    async def reach(request: Request, response: Response) -> Reach:  # pyright: ignore[reportUnusedFunction]
        response.headers.update(NO_STORE)
        return Reach(run=run_id, admin_open=admin_open(request))

    @app.post("/api/login/device")
    async def start_device() -> DeviceStarted:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch("device_code")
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
    async def poll_device(key: str, request: Request, response: Response) -> DeviceStatus:  # pyright: ignore[reportUnusedFunction]
        login = need_twitch("device_code")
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
        await log_in(viewer, request, response)
        return DeviceStatus(status="done", viewer=viewer)

    @app.post("/api/login/dev")
    async def dev_login(body: DevLogin, request: Request, response: Response) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        if not settings.dev_login:
            raise HTTPException(404)
        viewer = Viewer(
            id=f"{DEV_ID_PREFIX}{body.name}", login=body.name.lower(), display_name=body.name
        )
        await log_in(viewer, request, response)
        return viewer

    @app.post("/api/logout")
    async def logout(request: Request, response: Response) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            await sessions.delete(token)
        response.delete_cookie(SESSION_COOKIE)
        operator = request.cookies.get(OPERATOR_COOKIE)
        if operator:
            await sessions.delete_operator(operator)
        response.delete_cookie(OPERATOR_COOKIE)
        return {"ok": True}

    def entries(pick: Callable[[AdminContribution], Sequence[AdminModule]]) -> list[AdminEntry]:
        return [
            AdminEntry(
                feature=c.feature, feature_title=c.title, key=m.key, title=m.title, module=m.module
            )
            for c in admin_contributions
            for m in pick(c)
        ]

    pages_of_features = entries(lambda c: c.pages)
    tools = entries(lambda c: c.tools)
    tabs = entries(lambda c: c.tabs)
    columns = [
        PlayerColumn(key=f"{c.feature}/{key}", title=title)
        for c in admin_contributions
        for key, title in c.columns.items()
    ]
    sort_keys = {"name", "login", *(column.key for column in columns)}

    async def all_players(query: str) -> list[PlayerListEntry]:
        finders = [(c.feature, c.find_players) for c in admin_contributions if c.find_players]
        found = await asyncio.gather(*(find(query) for _, find in finders))
        return merge_players(
            {feature: rows for (feature, _), rows in zip(finders, found, strict=True)}
        )

    @app.get("/api/admin/menu")
    async def admin_menu(_: CurrentAdmin) -> AdminMenu:  # pyright: ignore[reportUnusedFunction]
        return AdminMenu(
            pages=pages_of_features,
            tools=tools,
            tabs=tabs,
            setups=[
                SetupEntry(feature=s.feature, title=s.title, module=s.module, ready=s.ready)
                for s in setups  # built anew, because `ready` changes
            ],
        )

    @app.post("/api/admin/restart", status_code=202)
    async def restart(admin: CurrentAdmin) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        """Answers before the restart; the page then waits for another run (``/api/reach``)."""
        if on_restart is None:
            raise HTTPException(503, "The system can't be restarted from here.")
        logger.info("Admin %s restarts the system", admin.login)
        await on_restart(admin.login)
        return {"ok": True}

    @app.get("/api/admin/players")
    async def list_players(  # pyright: ignore[reportUnusedFunction]
        _: CurrentAdmin,
        q: Annotated[str, Query(max_length=50)] = "",
        sort: Annotated[str, Query(max_length=100)] = "",
        limit: Annotated[int, Query(ge=1, le=1000)] = 50,
    ) -> PlayerList:
        """``sort``: ``name``, ``login`` or a column's key, with a leading ``-`` for descending
        order. Without it, the best matches come first."""
        key = sort.removeprefix("-")
        if key and key not in sort_keys:
            raise HTTPException(422, f"Can't sort by {key!r}.")
        query = q.strip()
        found = rank_players(await all_players(query), query)
        if key:
            found = sort_players(found, key, descending=sort.startswith("-"))
        return PlayerList(columns=columns, players=found[:limit], total=len(found))

    @app.get("/api/admin/players/{player_id}")
    async def one_player(player_id: str, _: CurrentAdmin) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        for player in await all_players(""):
            if player.id == player_id:
                return Viewer(id=player.id, login=player.login, display_name=player.display_name)
        raise HTTPException(404, "No feature knows this player.")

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
            app.mount(prefix, PageFiles(contribution.pages_dir))

    mount_kit(app)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


def merge_players(found: Mapping[str, Sequence[PlayerRow]]) -> list[PlayerListEntry]:
    """One entry per player with the values of every feature. ``found``: feature → its rows. If
    they disagree about a name, the first feature wins."""
    merged: dict[str, PlayerListEntry] = {}
    for feature, rows in found.items():
        for row in rows:
            entry = merged.setdefault(
                row.player.id, PlayerListEntry(**row.player.model_dump(), values={})
            )
            entry.values.update({f"{feature}/{key}": value for key, value in row.values.items()})
    return list(merged.values())


def rank_players(players: Sequence[PlayerListEntry], query: str) -> list[PlayerListEntry]:
    """Exact login matches first, then logins starting with ``query``, then the rest, each by
    display name."""
    q = query.lower()

    def rank(player: PlayerListEntry) -> tuple[int, str]:
        login = player.login.lower()
        closeness = 0 if login == q else 1 if login.startswith(q) else 2
        return closeness, player.display_name.lower()

    return sorted(players, key=rank)


def sort_players(
    players: Sequence[PlayerListEntry], key: str, *, descending: bool
) -> list[PlayerListEntry]:
    """By ``name``, ``login`` or a column. Equal ones keep their order; players without a value
    in the column come last either way."""

    def value(player: PlayerListEntry) -> str | int | float | None:
        if key == "name":
            return player.display_name
        return player.login if key == "login" else player.values.get(key)

    def rank(player: PlayerListEntry) -> tuple[bool, str | int | float]:
        found = value(player)
        # Numbers and texts can't be compared; a column should have only one of them.
        return (True, found.lower()) if isinstance(found, str) else (False, found or 0)

    known = [player for player in players if value(player) is not None]
    unknown = [player for player in players if value(player) is None]
    return [*sorted(known, key=rank, reverse=descending), *unknown]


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
