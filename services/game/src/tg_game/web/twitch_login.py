"""Who is this viewer? Twitch logins for the player page.

Both flows only prove identity: they request no scopes, read the viewer's id, login and
display name once, and revoke the token right away. Nothing is stored but the session.

- **Device code** (https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow):
  :meth:`TwitchLogin.start_device` gets a code the viewer confirms on twitch.tv/activate,
  :meth:`TwitchLogin.poll_device` asks Twitch whether they did. No redirect, so it works
  from any address the page is reached at.
- **Redirect** (implicit grant flow): :meth:`TwitchLogin.authorize_url` sends the viewer to
  Twitch, which returns an access token in the URL fragment of ``redirect_url``; the page
  posts it to us and :meth:`TwitchLogin.viewer_from_token` checks it.
"""

import contextlib
import json
from dataclasses import dataclass
from typing import Any, Literal, cast
from urllib.parse import urlencode

import httpx2

from tg_contracts import Viewer

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"


@dataclass(frozen=True)
class TwitchApp:
    """The streamer's Twitch application (from ``config/twitch.toml``)."""

    client_id: str | None
    auth_url: str = "https://id.twitch.tv/oauth2"
    api_url: str = "https://api.twitch.tv/helix"


class LoginFailedError(Exception):
    """Twitch said no (denied, expired, wrong app); the message is for the viewer."""


@dataclass(frozen=True)
class DeviceLogin:
    device_code: str
    user_code: str
    verification_uri: str
    expires_in: float
    interval: float


type DevicePending = Literal["pending", "slow_down"]


class TwitchLogin:
    def __init__(self, app: TwitchApp, http: httpx2.AsyncClient) -> None:
        if not app.client_id:
            raise ValueError("A Twitch login needs the app's client_id")
        self._app = app
        self._client_id = app.client_id
        self._http = http

    def authorize_url(self, redirect_url: str, state: str) -> str:
        query = urlencode(
            {
                "client_id": self._client_id,
                "redirect_uri": redirect_url,
                "response_type": "token",
                "scope": "",
                "state": state,
            }
        )
        return f"{self._app.auth_url}/authorize?{query}"

    async def start_device(self) -> DeviceLogin:
        response = await self._http.post(
            f"{self._app.auth_url}/device", data={"client_id": self._client_id, "scopes": ""}
        )
        if response.is_client_error:
            raise LoginFailedError(f"Twitch refused to start the login: {_message(response)}")
        response.raise_for_status()
        data: dict[str, Any] = response.json()
        return DeviceLogin(
            device_code=data["device_code"],
            user_code=data["user_code"],
            verification_uri=data["verification_uri"],
            expires_in=float(data.get("expires_in", 1800)),
            interval=float(data.get("interval", 5)),
        )

    async def poll_device(self, device_code: str) -> Viewer | DevicePending:
        """Ask once whether the viewer confirmed the code."""
        response = await self._http.post(
            f"{self._app.auth_url}/token",
            data={
                "client_id": self._client_id,
                "scopes": "",
                "device_code": device_code,
                "grant_type": DEVICE_GRANT,
            },
        )
        if response.is_success:
            return await self.viewer_from_token(response.json()["access_token"])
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
        """Who the token belongs to; checks it was issued to our app, then revokes it."""
        try:
            response = await self._http.get(
                f"{self._app.auth_url}/validate",
                headers={"Authorization": f"OAuth {access_token}"},
            )
            if not response.is_success:
                raise LoginFailedError("Twitch didn't accept the login. Try again.")
            identity: dict[str, Any] = response.json()
            if identity.get("client_id") != self._client_id:
                # A token of another app: someone tries to log in as whoever it belongs to.
                raise LoginFailedError("That login is not for this app.")
            user_id = str(identity["user_id"])
            login = str(identity["login"])
            response = await self._http.get(
                f"{self._app.api_url}/users",
                params={"id": user_id},
                headers={"Authorization": f"Bearer {access_token}", "Client-Id": self._client_id},
            )
            users: list[dict[str, Any]] = []
            if response.is_success:
                users = response.json().get("data", [])
            display_name = str(users[0].get("display_name") or login) if users else login
            return Viewer(id=user_id, login=login, display_name=display_name)
        finally:
            await self._revoke(access_token)

    async def _revoke(self, access_token: str) -> None:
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
