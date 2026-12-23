"""Who is this viewer? Twitch logins for the player page.

Both flows only prove identity: they request no scopes, read the viewer's id, login and
display name once, and revoke the token right away. Nothing is stored but the session.

- **Device code** (https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow):
  :meth:`TwitchLogin.start_device` gets a code the viewer confirms on twitch.tv/activate,
  :meth:`TwitchLogin.poll_device` asks Twitch whether they did. No redirect, so it works
  from any address the page is reached at.
- **Redirect** (authorization code flow with PKCE): :meth:`TwitchLogin.authorize_url` sends the
  viewer to Twitch with the hash of a random secret (the *verifier*). Twitch sends the browser
  back with a one-time code, and :meth:`TwitchLogin.token_from_code` trades code + verifier for
  a token. The verifier replaces a client secret: a stolen code is useless without it.
"""

import base64
import contextlib
import hashlib
import json
import logging
from dataclasses import dataclass
from typing import Any, Literal, cast
from urllib.parse import urlencode

import httpx2

from tg_contracts import Viewer

logger = logging.getLogger(__name__)

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
TOO_MANY_REQUESTS = 429


@dataclass(frozen=True)
class TwitchApp:
    """The streamer's Twitch application (from ``config/twitch.toml``)."""

    client_id: str | None
    auth_url: str = "https://id.twitch.tv/oauth2"
    api_url: str = "https://api.twitch.tv/helix"


class LoginFailedError(Exception):
    """Twitch said no (denied, expired, wrong app); the message is for the viewer."""


class LoginUnavailableError(LoginFailedError):
    """Twitch didn't answer properly (network trouble, 5xx, rate limit); asking again can work."""

    def __init__(self) -> None:
        super().__init__("Twitch isn't answering right now. Try again in a moment.")


@dataclass(frozen=True)
class DeviceLogin:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: float
    interval: float


@dataclass(frozen=True)
class DeviceConfirmed:
    """The viewer confirmed the code. Twitch hands out this token only once."""

    access_token: str


type DevicePending = Literal["pending", "slow_down"]


class TwitchLogin:
    def __init__(self, app: TwitchApp, http: httpx2.AsyncClient) -> None:
        if not app.client_id:
            raise ValueError("A Twitch login needs the app's client_id")
        self._app = app
        self._client_id = app.client_id
        self._http = http

    def authorize_url(self, redirect_url: str, state: str, verifier: str) -> str:
        digest = hashlib.sha256(verifier.encode()).digest()
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_url,
                "response_type": "code",
                "scope": "",
                "state": state,
                "code_challenge": base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
                "code_challenge_method": "S256",
            }
        )
        return f"{self._app.auth_url}/authorize?{query}"

    async def token_from_code(self, code: str, verifier: str, redirect_url: str) -> str:
        """The access token for the code Twitch sent the browser back with."""
        response = await self._ask(
            "POST",
            f"{self._app.auth_url}/token",
            data={
                "client_id": self._client_id,
                "code": code,
                "code_verifier": verifier,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_url,
            },
        )
        if not response.is_success:
            raise LoginFailedError(f"Twitch login failed: {_message(response)}")
        return response.json()["access_token"]

    async def start_device(self) -> DeviceLogin:
        response = await self._ask(
            "POST",
            f"{self._app.auth_url}/device",
            data={"client_id": self._client_id, "scopes": ""},
        )
        if not response.is_success:
            raise LoginFailedError(f"Twitch refused to start the login: {_message(response)}")
        data: dict[str, Any] = response.json()
        return DeviceLogin(
            device_code=data["device_code"],
            user_code=data["user_code"],
            verification_uri=data["verification_uri"],
            expires_in=float(data.get("expires_in", 1800)),
            interval=float(data.get("interval", 5)),
        )

    async def poll_device(self, device_code: str) -> DeviceConfirmed | DevicePending:
        """Ask once whether the viewer confirmed the code."""
        response = await self._ask(
            "POST",
            f"{self._app.auth_url}/token",
            data={
                "client_id": self._client_id,
                "scopes": "",
                "device_code": device_code,
                "grant_type": DEVICE_GRANT,
            },
        )
        if response.is_success:
            return DeviceConfirmed(response.json()["access_token"])
        match _message(response):
            case "authorization_pending":
                return "pending"
            case "slow_down":
                return "slow_down"
            case "invalid device code" | "expired_token":
                raise LoginFailedError("The code expired. Start again.")
            case "access_denied" | "authorization_denied":
                raise LoginFailedError("The login was declined on Twitch.")
            case message:
                raise LoginFailedError(f"Twitch login failed: {message}")

    async def viewer_from_token(self, access_token: str) -> Viewer:
        """Who the token belongs to; checks it was issued to our app, then revokes it.

        Only :class:`LoginUnavailableError` leaves the token valid: ask again with it, or
        :meth:`revoke` it.
        """
        response = await self._ask(
            "GET",
            f"{self._app.auth_url}/validate",
            headers={"Authorization": f"OAuth {access_token}"},
        )
        try:
            if not response.is_success:
                raise LoginFailedError("Twitch didn't accept the login. Try again.")
            identity: dict[str, Any] = response.json()
            if identity.get("client_id") != self._client_id:
                # A token of another app: someone tries to log in as whoever it belongs to.
                raise LoginFailedError("That login is not for this app.")
            user_id = str(identity["user_id"])
            login = str(identity["login"])
            display_name = await self._display_name(user_id, access_token) or login
            return Viewer(id=user_id, login=login, display_name=display_name)
        finally:
            await self.revoke(access_token)

    async def _display_name(self, user_id: str, access_token: str) -> str | None:
        """``None`` if Twitch doesn't tell: no reason to fail a login."""
        try:
            response = await self._ask(
                "GET",
                f"{self._app.api_url}/users",
                params={"id": user_id},
                headers={"Authorization": f"Bearer {access_token}", "Client-Id": self._client_id},
            )
        except LoginUnavailableError:
            return None
        users: list[dict[str, Any]] = response.json().get("data", []) if response.is_success else []
        return str(users[0].get("display_name") or "") if users else None

    async def _ask(
        self,
        method: str,
        url: str,
        *,
        data: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        """Send a request; raises :class:`LoginUnavailableError` if a retry could help."""
        try:
            response = await self._http.request(
                method, url, data=data, params=params, headers=headers
            )
        except httpx2.TransportError as error:
            logger.warning("Player login: can't reach Twitch (%s)", error or type(error).__name__)
            raise LoginUnavailableError from error
        if response.is_server_error or response.status_code == TOO_MANY_REQUESTS:
            logger.warning("Player login: Twitch answered %s", response.status_code)
            raise LoginUnavailableError
        return response

    async def revoke(self, access_token: str) -> None:
        with contextlib.suppress(httpx2.HTTPError):  # it expires anyway; we never stored it
            await self._http.post(
                f"{self._app.auth_url}/revoke",
                data={"client_id": self._client_id, "token": access_token},
            )


def _message(response: httpx2.Response) -> str:
    """Twitch's error text: ``{"status": 400, "message": "..."}``."""
    try:
        body: object = response.json()
    except json.JSONDecodeError:
        return response.text or str(response.status_code)
    if isinstance(body, dict):
        message = cast(dict[str, object], body).get("message")
        if isinstance(message, str):
            return message
    return str(response.status_code)
