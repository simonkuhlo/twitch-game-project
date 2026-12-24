"""Does the player page's public address lead to the running game?

The manager opens the address like a visitor would, through DNS and the tunnel, and compares
what ``/api/reach`` answers with the player page it runs itself. Everything that can go wrong on
the way gets its own :data:`Reached`, which the setup page explains.
"""

import logging
import socket
import ssl
from collections.abc import Iterator
from http import HTTPStatus

import httpx2
from pydantic import BaseModel, ValidationError

from tg_manager.api import InternetCheck, Reached

logger = logging.getLogger(__name__)

TIMEOUT_S = 10
CLOUDFLARE_TUNNEL_ERROR = 530
"""Cloudflare's own status: no tunnel is connected (its errors 1016 and 1033)."""


class _Reach(BaseModel):
    """The part of the player page's answer that is needed (``tg_game.web.access.Reach``)."""

    run: str
    admin_open: bool


def new_client() -> httpx2.AsyncClient:
    return httpx2.AsyncClient(timeout=TIMEOUT_S)


async def check_address(http: httpx2.AsyncClient, address: str, run_id: str) -> InternetCheck:
    """Open ``address`` and tell whether the player page with ``run_id`` answers there."""
    try:
        response = await http.get(f"{address}/api/reach")
    except httpx2.RequestError as error:
        logger.info("%s can't be opened: %s", address, error or type(error).__name__)
        return InternetCheck(address=address, outcome=_reason(error))
    outcome, admin_open = _read(response, run_id)
    logger.info("%s answers with %s: %s", address, response.status_code, outcome)
    return InternetCheck(
        address=address, outcome=outcome, status=response.status_code, admin_open=admin_open
    )


def _reason(error: BaseException) -> Reached:
    causes = list(_causes(error))
    if any(isinstance(c, socket.gaierror) for c in causes):
        return "unknown_address"
    if any(isinstance(c, ssl.SSLError) for c in causes):
        return "no_https"
    return "unreachable"


def _causes(error: BaseException | None) -> Iterator[BaseException]:
    while error is not None:
        yield error
        error = error.__cause__ or error.__context__


def _read(response: httpx2.Response, run_id: str) -> tuple[Reached, bool | None]:
    match response.status_code:
        case HTTPStatus.OK:
            try:
                reach = _Reach.model_validate_json(response.content)
            except ValidationError:
                return "other_site", None
            return ("reached", reach.admin_open) if reach.run == run_id else ("other_game", None)
        case HTTPStatus.BAD_REQUEST if "invalid host" in response.text.lower():
            # One of our servers, but not the player page: that one knows its own address.
            return "wrong_port", None
        case HTTPStatus.BAD_GATEWAY | HTTPStatus.SERVICE_UNAVAILABLE | HTTPStatus.GATEWAY_TIMEOUT:
            return "game_not_found", None
        case status if status == CLOUDFLARE_TUNNEL_ERROR:
            return "no_tunnel", None
        case _:
            return "other_site", None
