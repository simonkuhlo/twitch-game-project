"""The streamer in the admin area without a login: one-time links from the manager.

The manager runs on the streamer's computer and can already change every setting, admins
included. So it may ask the player page for a link that opens the admin area
(:meth:`OperatorLinks.create`). Whoever opens the link gets an *operator session*: a cookie of
its own, apart from the players' logins, because the operator is not a player and may not even
have Twitch.

- A link works once and for a short time. Only the hash of its token is kept, in memory.
- Links and operator sessions only work on the computer the game runs on
  (:func:`on_this_computer`), whatever ``admin_from_internet`` says.
"""

import hashlib
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv6Address, ip_address

from fastapi import Request

OPERATOR_COOKIE = "tgame_operator"


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class _Link:
    page: str
    expires_at: float


class OperatorLinks:
    """The links that were created and not used yet."""

    def __init__(self, *, seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        self._seconds = seconds
        self._clock = clock
        self._links: dict[str, _Link] = {}

    def create(self, page: str) -> str:
        """A token that leads to ``page`` once."""
        now = self._clock()
        self._links = {key: link for key, link in self._links.items() if link.expires_at > now}
        token = secrets.token_urlsafe(32)
        self._links[token_hash(token)] = _Link(page, now + self._seconds)
        return token

    def use(self, token: str) -> str | None:
        """The page the token leads to; ``None`` if it is unknown, used or too old."""
        link = self._links.pop(token_hash(token), None)
        return None if link is None or link.expires_at <= self._clock() else link.page


def on_this_computer(request: Request) -> bool:
    """Whether the browser runs on the same computer: it connects from a loopback address or
    from the very address it connects to. Never true behind a proxy that says so."""
    if "x-forwarded-for" in request.headers or request.client is None:
        return False
    client = _address(request.client.host)
    server: tuple[str, int | None] | None = request.scope.get("server")
    if client is None:
        return False
    return client.is_loopback or (server is not None and client == _address(server[0]))


def _address(text: str) -> IPv4Address | IPv6Address | None:
    try:
        address = ip_address(text)
    except ValueError:
        return None
    mapped = address.ipv4_mapped if isinstance(address, IPv6Address) else None
    return mapped or address
