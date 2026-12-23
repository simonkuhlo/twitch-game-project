"""A minimal obs-websocket v5 client: just what the gateway needs.

The protocol (https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md)
is JSON over WebSocket. Every message is ``{"op": <opcode>, "d": {...}}``:

    server → client  op 0  Hello            protocol version, optional auth challenge
    client → server  op 1  Identify         rpc version, auth response, event subscriptions
    server → client  op 2  Identified       handshake done
    server → client  op 5  Event            e.g. CurrentProgramSceneChanged
    client → server  op 6  Request          e.g. GetCurrentProgramScene
    server → client  op 7  RequestResponse  answer to a request, matched by requestId
"""

import base64
import hashlib
import json
from itertools import count
from typing import Any

from pydantic import BaseModel
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import ConnectionClosed
from websockets.typing import Subprotocol

RPC_VERSION = 1
SUBPROTOCOL = "obswebsocket.json"


class OpCode:
    HELLO = 0
    IDENTIFY = 1
    IDENTIFIED = 2
    EVENT = 5
    REQUEST = 6
    REQUEST_RESPONSE = 7


class EventSubscription:
    """Bit flags: which event categories OBS should send us."""

    SCENES = 1 << 2


AUTHENTICATION_FAILED = 4009
"""WebSocket close code OBS uses for a wrong password."""


class ObsAuthError(Exception):
    """OBS rejected us or needs a password we don't have. Retrying won't help."""


class ObsPasswordNeededError(ObsAuthError):
    """OBS needs a password, but none is set."""


class ObsRequestError(Exception):
    """OBS refused a request, e.g. because a scene doesn't exist (any more)."""


class ObsMessage(BaseModel):
    op: int
    d: dict[str, Any]


def auth_response(password: str, salt: str, challenge: str) -> str:
    """The challenge-response from the protocol docs: no password is ever sent."""
    secret = base64.b64encode(hashlib.sha256((password + salt).encode()).digest()).decode()
    return base64.b64encode(hashlib.sha256((secret + challenge).encode()).digest()).decode()


async def receive(connection: ClientConnection) -> ObsMessage:
    return ObsMessage.model_validate(json.loads(await connection.recv()))


async def send(connection: ClientConnection, op: int, data: dict[str, Any]) -> None:
    await connection.send(json.dumps({"op": op, "d": data}))


async def open_session(
    url: str, password: str | None, event_subscriptions: int
) -> ClientConnection:
    """Connect and complete the Hello/Identify handshake. Raises ``ObsAuthError``."""
    connection = await connect(url, subprotocols=[Subprotocol(SUBPROTOCOL)])
    try:
        hello = await receive(connection)
        if hello.op != OpCode.HELLO:
            raise ConnectionError(f"Expected Hello from OBS, got op {hello.op}")

        identify: dict[str, Any] = {
            "rpcVersion": RPC_VERSION,
            "eventSubscriptions": event_subscriptions,
        }
        challenge = hello.d.get("authentication")
        if challenge is not None:
            if not password:
                raise ObsPasswordNeededError(
                    "OBS requires a password: set `password` in config/obs.local.toml"
                )
            identify["authentication"] = auth_response(
                password, challenge["salt"], challenge["challenge"]
            )
        await send(connection, OpCode.IDENTIFY, identify)

        try:
            identified = await receive(connection)
        except ConnectionClosed as closed:
            if closed.rcvd is not None and closed.rcvd.code == AUTHENTICATION_FAILED:
                raise ObsAuthError("OBS rejected the password") from closed
            raise
        if identified.op != OpCode.IDENTIFIED:
            raise ConnectionError(f"Expected Identified from OBS, got op {identified.op}")
    except BaseException:
        await connection.close()
        raise
    return connection


class ObsSession:
    """Requests on an open connection, one after the other, each waiting for its answer."""

    def __init__(self, connection: ClientConnection) -> None:
        self._connection = connection
        self._ids = count(1)

    async def request(self, kind: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        """The answer's data. Raises :class:`ObsRequestError` if OBS refuses."""
        request_id = f"{kind}-{next(self._ids)}"
        message = {"requestType": kind, "requestId": request_id, "requestData": data or {}}
        await send(self._connection, OpCode.REQUEST, message)
        while True:
            answer = await receive(self._connection)
            if answer.op != OpCode.REQUEST_RESPONSE or answer.d.get("requestId") != request_id:
                continue
            status = answer.d.get("requestStatus", {})
            if not status.get("result"):
                reason = status.get("comment") or f"code {status.get('code')}"
                raise ObsRequestError(f"OBS refused {kind}: {reason}")
            return answer.d.get("responseData") or {}
