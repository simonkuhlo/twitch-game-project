"""Signing in to Twitch with the Device Code Flow, and keeping the token fresh.

The flow (https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow)
needs no web server and no client secret, which suits a local app:

1. ``POST /oauth2/device`` with our client ID and scopes → a ``user_code`` and a URL.
2. The streamer opens the URL, logs in and confirms the code.
3. Meanwhile we poll ``POST /oauth2/token``; it answers ``authorization_pending`` until
   step 2 is done, then returns an access token (valid ~4 hours) and a refresh token.

Access tokens are renewed with the refresh token. For public clients each refresh token
works only once, so the new pair is saved immediately. Twitch also asks apps to check
their token with ``GET /oauth2/validate`` on start and then hourly.
"""

import asyncio
import contextlib
import json
import logging
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, cast

import httpx2
from pydantic import BaseModel, ConfigDict, ValidationError

from tg_twitch_gateway.settings import SCOPES, TwitchSettings

logger = logging.getLogger(__name__)

DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
VALIDATE_INTERVAL_SECONDS = 3600
VALIDATE_RETRY_SECONDS = 60
UNAUTHORIZED = 401
TOO_MANY_REQUESTS = 429

type LoginNeeded = Callable[[str, str], Awaitable[None]]
"""Called with the verification URL and the user code when the streamer has to log in."""


def is_temporary(status: int) -> bool:
    """Whether an HTTP error is Twitch's trouble of the moment (5xx) or a rate limit (429),
    so the same request can succeed later."""
    return status >= 500 or status == TOO_MANY_REQUESTS


class TwitchAuthError(Exception):
    """Login failed or was revoked, and can't be fixed without the streamer."""


class Token(BaseModel):
    model_config = ConfigDict(frozen=True)

    access_token: str
    refresh_token: str
    scopes: tuple[str, ...] = ()


class TwitchUser(BaseModel):
    """The account the token belongs to: the broadcaster."""

    model_config = ConfigDict(frozen=True)

    user_id: str
    login: str
    client_id: str
    """The application the token was made for."""


class TokenStore:
    """The token as a JSON file. Keep it out of git (``data/`` is ignored)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Token | None:
        try:
            return Token.model_validate_json(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValidationError) as error:
            logger.warning("Ignoring unreadable token file %s: %s", self.path, error)
            return None

    def save(self, token: Token) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(token.model_dump_json(indent=2), encoding="utf-8")
        temporary.replace(self.path)  # atomic: never leaves a half-written file behind

    def clear(self) -> None:
        with contextlib.suppress(FileNotFoundError):
            self.path.unlink()


def forget_login(settings: TwitchSettings) -> None:
    """Delete the stored login, so the gateway asks for a new one when it starts."""
    TokenStore(settings.token_file).clear()


class TwitchAuth:
    """Owns the current token. Helix calls ask it for the token and to refresh it."""

    def __init__(
        self,
        http: httpx2.AsyncClient,
        settings: TwitchSettings,
        *,
        on_login_needed: LoginNeeded | None = None,
    ) -> None:
        if settings.client_id is None:
            raise ValueError("client_id is required")
        self.client_id = settings.client_id
        self._http = http
        self._url = settings.auth_url
        self._store = TokenStore(settings.token_file)
        self._token: Token | None = None
        self._refresh_lock = asyncio.Lock()
        self._on_login_needed = on_login_needed

    @property
    def access_token(self) -> str:
        if self._token is None:
            raise TwitchAuthError("Not signed in")
        return self._token.access_token

    async def sign_in(self) -> TwitchUser:
        """Use the stored token (refreshing it if needed), or log in from scratch."""
        token = self._store.load()
        if token is not None and set(SCOPES) <= set(token.scopes):
            self._token = token
            user = await self.validate()
            if user is None:
                with contextlib.suppress(TwitchAuthError):
                    await self.refresh(token.access_token)
                    user = await self.validate()
            if user is not None:
                return user
            logger.info("Stored Twitch login is no longer valid")
        elif token is not None:
            logger.info("Stored Twitch login lacks permissions this version needs")

        self._set(await self._device_flow())
        # Renew it once right away. With an app of the type "Confidential" everything works
        # except this, which would only show hours later, when the access token expires.
        await self.refresh(self.access_token)
        user = await self.validate()
        if user is None:
            raise TwitchAuthError("Twitch rejected the token it just issued")
        return user

    async def validate(self) -> TwitchUser | None:
        """Who the token belongs to; ``None`` if it is invalid, expired or another app's."""
        response = await self._http.get(
            f"{self._url}/validate", headers={"Authorization": f"OAuth {self.access_token}"}
        )
        if response.status_code == UNAUTHORIZED:
            return None
        response.raise_for_status()
        user = TwitchUser.model_validate(response.json())
        return user if user.client_id == self.client_id else None

    async def refresh(self, stale_access_token: str) -> None:
        """Get a new access token, unless someone else already replaced ``stale_access_token``.

        Several requests can hit an expired token at once. The lock and the check make
        sure only one of them refreshes, since each refresh token works only once.

        Raises :class:`TwitchAuthError` if Twitch refuses, which needs a new login. Temporary
        errors raise ``httpx2.HTTPStatusError`` or ``httpx2.TransportError`` and keep the
        stored login, so the refresh can be tried again.
        """
        async with self._refresh_lock:
            if self._token is None or self._token.access_token != stale_access_token:
                return
            response = await self._http.post(
                f"{self._url}/token",
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": self._token.refresh_token,
                    "client_id": self.client_id,
                },
            )
            if response.is_client_error and not is_temporary(response.status_code):
                self._store.clear()
                reason = error_message(response)
                if "client secret" in reason.lower():
                    raise TwitchAuthError(
                        f"The Twitch application has the wrong client type ({reason}). It must "
                        "be 'Public'. Register a new application with that type in the Twitch "
                        "developer console and use its client ID."
                    )
                raise TwitchAuthError(
                    f"Twitch refused to renew the login ({reason}). Restart to log in again."
                )
            response.raise_for_status()
            self._set(_token(response.json()))
            logger.info("Renewed the Twitch access token")

    async def keep_validating(self) -> None:
        """Validate hourly, as Twitch requires. Raises when the login was revoked.

        Network trouble is not a revoked login: then it tries again a minute later.
        """
        delay = VALIDATE_INTERVAL_SECONDS
        while True:
            await asyncio.sleep(delay)
            try:
                if await self.validate() is None:
                    await self.refresh(self.access_token)
                    if await self.validate() is None:
                        raise TwitchAuthError("The Twitch login was revoked")
            except (httpx2.TransportError, httpx2.HTTPStatusError) as error:
                logger.warning("Can't validate the Twitch login (%s); retrying in 60s", error)
                delay = VALIDATE_RETRY_SECONDS
            else:
                delay = VALIDATE_INTERVAL_SECONDS

    async def _device_flow(self) -> Token:
        response = await self._http.post(
            f"{self._url}/device", data={"client_id": self.client_id, "scopes": " ".join(SCOPES)}
        )
        if response.is_client_error and not is_temporary(response.status_code):
            reason = error_message(response)
            if reason.lower() == "invalid client":
                raise TwitchAuthError(
                    "Twitch doesn't know this client ID. Copy the Client ID of your application "
                    "again (not its name or a client secret)."
                )
            raise TwitchAuthError(
                f"Twitch refused to start the login ({reason}). "
                "Is client_id right, and is the app's client type 'Public'?"
            )
        response.raise_for_status()
        device: dict[str, Any] = response.json()
        interval = float(device.get("interval", 5))
        logger.warning(
            "Twitch login needed: open %s and confirm the code %s (log in as the broadcaster)",
            device["verification_uri"],
            device["user_code"],
        )
        if self._on_login_needed is not None:
            await self._on_login_needed(device["verification_uri"], device["user_code"])

        while True:
            await asyncio.sleep(interval)
            response = await self._http.post(
                f"{self._url}/token",
                data={
                    "client_id": self.client_id,
                    "scopes": " ".join(SCOPES),
                    "device_code": device["device_code"],
                    "grant_type": DEVICE_GRANT,
                },
            )
            if response.is_success:
                logger.info("Twitch login confirmed")
                return _token(response.json())
            if is_temporary(response.status_code):
                logger.debug("Twitch is busy (%s); asking again", response.status_code)
                continue  # the code stays valid
            match error_message(response):
                case "authorization_pending":
                    continue
                case "slow_down":
                    interval += 5
                case message:
                    raise TwitchAuthError(f"Twitch login failed: {message}. Restart to try again.")

    def _set(self, token: Token) -> None:
        self._token = token
        self._store.save(token)


def _token(data: dict[str, Any]) -> Token:
    return Token(
        access_token=data["access_token"],
        refresh_token=data["refresh_token"],
        scopes=tuple(data.get("scope") or ()),
    )


def error_message(response: httpx2.Response) -> str:
    """Twitch's error text: ``{"status": 400, "message": "..."}``."""
    try:
        body: object = response.json()
    except json.JSONDecodeError:
        return response.text or str(response.status_code)
    if isinstance(body, dict):
        message = cast(dict[str, object], body).get("message")  # JSON keys are strings
        if isinstance(message, str):
            return message
    return str(response.status_code)
