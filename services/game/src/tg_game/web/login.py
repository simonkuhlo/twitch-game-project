"""The ways to log in. Only the configured one (``login`` in ``config/web.toml``) answers.

- ``/login/twitch?next=``        starts the redirect login; ``next`` is the page to return to
- ``/login/callback``            where Twitch sends the browser back; logs in, goes to ``next``
- ``/login/operator/{token}``    a one-time link from the manager: opens the admin area without
                                 a login, on this computer only (:mod:`tg_game.web.operator`)
- ``POST /api/login/device``     start a device code login; ``POST .../{id}`` polls it
- ``POST /api/login/dev``        log in without Twitch (``dev_login`` only)
"""

import logging
import secrets
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Literal
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from tg_contracts import Viewer
from tg_game.web.access import SESSION_COOKIE, Access
from tg_game.web.admins import DEV_ID_PREFIX
from tg_game.web.operator import OPERATOR_COOKIE, OperatorLinks
from tg_game.web.pages import PageLink, may_return_to
from tg_game.web.sessions import SessionStore
from tg_game.web.settings import WebSettings
from tg_game.web.twitch_login import (
    DeviceConfirmed,
    LoginFailedError,
    LoginUnavailableError,
    TwitchLogin,
)
from tg_runtime import NO_STORE

logger = logging.getLogger(__name__)

LOGIN_COOKIE = "tgame_login"
"""The redirect login under way: ``<state>.<PKCE verifier>.<page to return to>``."""
MAX_PENDING_LOGINS = 200

type OnLogin = Callable[[Viewer, bool], Awaitable[None]]
"""Called after a login with the viewer and whether it was at the internet address."""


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


@dataclass(frozen=True)
class _Logins:
    """What the ways to log in share."""

    settings: WebSettings
    sessions: SessionStore
    twitch: TwitchLogin | None
    access: Access
    on_login: OnLogin | None

    def need_twitch(self, method: Literal["device_code", "redirect"]) -> TwitchLogin:
        if self.settings.login != method:
            raise HTTPException(404)
        if self.twitch is None:
            raise HTTPException(409, "Twitch login isn't set up: client_id is missing")
        return self.twitch

    async def log_in(self, viewer: Viewer, request: Request, response: Response) -> None:
        token = await self.sessions.create(viewer)
        at_public_address = self.access.at_public_address(request)
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=self.settings.session_days * 86400,
            httponly=True,
            samesite="strict",
            secure=at_public_address,
        )
        logger.info("%s logged in to the player page", viewer.display_name)
        if self.on_login is not None:
            await self.on_login(viewer, at_public_address)


def login_router(
    settings: WebSettings,
    sessions: SessionStore,
    twitch: TwitchLogin | None,
    access: Access,
    pages: Sequence[PageLink],
    *,
    links: OperatorLinks | None,
    on_login: OnLogin | None,
) -> APIRouter:
    router = APIRouter()
    logins = _Logins(settings, sessions, twitch, access, on_login)
    _add_redirect_routes(router, logins, pages)
    _add_operator_route(router, logins, links)
    _add_device_routes(router, logins)
    _add_dev_route(router, logins)
    return router


def _add_redirect_routes(router: APIRouter, logins: _Logins, pages: Sequence[PageLink]) -> None:
    settings, access = logins.settings, logins.access

    def login_origin(request: Request) -> str:
        """The address a redirect login runs at: Twitch must send the browser back to where
        it started, because cookies belong to one host name."""
        if access.at_public_address(request):
            return f"https://{settings.internet_host}"
        # The only plain HTTP host Twitch redirects to is localhost.
        return f"http://localhost:{request.url.port or 80}"

    @router.get("/login/twitch", include_in_schema=False)
    async def redirect_login(request: Request, next: str = "/") -> RedirectResponse:  # pyright: ignore[reportUnusedFunction]
        login = logins.need_twitch("redirect")
        page = next if may_return_to(next, pages) else "/"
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
            secure=access.at_public_address(request),
        )
        return response

    @router.get("/login/callback", include_in_schema=False)
    async def callback(  # pyright: ignore[reportUnusedFunction]
        request: Request,
        code: Annotated[str, Query(max_length=200)] = "",
        state: Annotated[str, Query(max_length=200)] = "",
    ) -> RedirectResponse:
        login = logins.need_twitch("redirect")
        cookie = request.cookies.get(LOGIN_COOKIE, "").split(".", 2)
        expected, verifier, page = cookie if len(cookie) == 3 else ("", "", "/")
        if not may_return_to(page, pages):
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
        await logins.log_in(viewer, request, response)
        return response


def _add_operator_route(router: APIRouter, logins: _Logins, links: OperatorLinks | None) -> None:
    settings, sessions, access = logins.settings, logins.sessions, logins.access

    @router.get("/login/operator/{token}", include_in_schema=False)
    async def operator_login(token: str, request: Request) -> RedirectResponse:  # pyright: ignore[reportUnusedFunction]
        # Used up even if it is refused: then it got into the wrong hands.
        page = links.use(token) if links is not None else None
        if not access.operator_allowed(request):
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


def _add_device_routes(router: APIRouter, logins: _Logins) -> None:
    pending: dict[str, _PendingDevice] = {}

    @router.post("/api/login/device")
    async def start_device() -> DeviceStarted:  # pyright: ignore[reportUnusedFunction]
        login = logins.need_twitch("device_code")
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

    @router.post("/api/login/device/{key}")
    async def poll_device(key: str, request: Request, response: Response) -> DeviceStatus:  # pyright: ignore[reportUnusedFunction]
        login = logins.need_twitch("device_code")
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
        await logins.log_in(viewer, request, response)
        return DeviceStatus(status="done", viewer=viewer)


def _add_dev_route(router: APIRouter, logins: _Logins) -> None:
    @router.post("/api/login/dev")
    async def dev_login(body: DevLogin, request: Request, response: Response) -> Viewer:  # pyright: ignore[reportUnusedFunction]
        if not logins.settings.dev_login:
            raise HTTPException(404)
        viewer = Viewer(
            id=f"{DEV_ID_PREFIX}{body.name}", login=body.name.lower(), display_name=body.name
        )
        await logins.log_in(viewer, request, response)
        return viewer
