"""Who sends a request, and from where: the viewer and the admin behind it.

Requests from the internet are never an admin's unless ``admin_from_internet`` is on. The
routes that tell a page about it are here too:

- ``/api/session``       who is logged in, how to log in, which feature pages exist
- ``/api/reach``         which run of the game answers, and how it sees the request
- ``POST /api/logout``
"""

from collections.abc import Awaitable, Callable
from typing import Literal

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel

from tg_contracts import Viewer
from tg_game.web.admins import AdminPolicy, dev_names
from tg_game.web.operator import on_this_computer
from tg_game.web.pages import PageLink
from tg_game.web.sessions import SessionStore
from tg_game.web.settings import WebSettings
from tg_runtime import NO_STORE, OPERATOR, Admin, is_admin, require_admin, viewer_of


class SessionInfo(BaseModel):
    viewer: Viewer | None
    login: Literal["device_code", "redirect"]
    twitch_ready: bool
    """False if Twitch logins can't work (no ``client_id`` configured)."""
    dev_login: bool
    dev_admins: list[str]
    """Names whose dev login is an admin's, to offer them with one click."""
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


class Access:
    """Tells viewers, admins and the operator apart."""

    def __init__(self, settings: WebSettings, sessions: SessionStore, policy: AdminPolicy) -> None:
        self._settings = settings
        self._sessions = sessions
        self._policy = policy

    async def identify_viewer(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Middleware: sets ``request.state.viewer`` and ``request.state.admin``."""
        token = request.cookies.get(self._settings.session_cookie)
        viewer = await self._sessions.viewer(token) if token else None
        request.state.viewer = viewer
        request.state.admin = await self._admin_of(request, viewer)
        return await call_next(request)

    def at_public_address(self, request: Request) -> bool:
        return request.headers.get("host", "").lower() == self._settings.internet_host

    def admin_open(self, request: Request) -> bool:
        """Whether admins may use the admin area from where the request comes from."""
        return self._settings.admin_from_internet or not self._from_internet(request)

    def operator_allowed(self, request: Request) -> bool:
        return on_this_computer(request) and not self._from_internet(request)

    def _from_internet(self, request: Request) -> bool:
        # Tunnels and proxies add X-Forwarded-For, whatever Host they pass on.
        return self.at_public_address(request) or "x-forwarded-for" in request.headers

    async def _admin_of(self, request: Request, viewer: Viewer | None) -> Admin | None:
        if viewer is not None and self.admin_open(request) and self._policy.is_admin(viewer):
            return Admin(login=viewer.login, viewer=viewer)
        token = request.cookies.get(self._settings.operator_cookie)
        if token and self.operator_allowed(request) and await self._sessions.is_operator(token):
            return Admin(login=OPERATOR)
        return None


def session_router(
    settings: WebSettings,
    sessions: SessionStore,
    access: Access,
    pages: list[PageLink],
    *,
    twitch_ready: bool,
    run_id: str,
) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/session")
    async def session(request: Request) -> SessionInfo:  # pyright: ignore[reportUnusedFunction]
        admin = require_admin(request) if is_admin(request) else None
        return SessionInfo(
            viewer=viewer_of(request),
            login=settings.login,
            twitch_ready=twitch_ready,
            dev_login=settings.dev_login,
            dev_admins=dev_names(settings.admins) if settings.dev_login else [],
            pages=pages,
            admin=admin is not None,
            operator=admin is not None and admin.viewer is None,
        )

    @router.get("/reach")
    async def reach(request: Request, response: Response) -> Reach:  # pyright: ignore[reportUnusedFunction]
        response.headers.update(NO_STORE)
        return Reach(run=run_id, admin_open=access.admin_open(request))

    @router.post("/logout")
    async def logout(request: Request, response: Response) -> dict[str, bool]:  # pyright: ignore[reportUnusedFunction]
        token = request.cookies.get(settings.session_cookie)
        if token:
            await sessions.delete(token)
        response.delete_cookie(settings.session_cookie)
        operator = request.cookies.get(settings.operator_cookie)
        if operator:
            await sessions.delete_operator(operator)
        response.delete_cookie(settings.operator_cookie)
        return {"ok": True}

    return router
