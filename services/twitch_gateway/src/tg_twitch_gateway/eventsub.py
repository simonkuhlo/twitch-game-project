"""An EventSub WebSocket client: how Twitch pushes events to a local app.

Protocol (https://dev.twitch.tv/docs/eventsub/handling-websocket-events/), JSON messages
``{"metadata": {"message_id", "message_type", ...}, "payload": {...}}``:

    session_welcome    first message: our ``session.id``. Within 10 seconds we must create
                       subscriptions for this session through the Helix API, or Twitch
                       closes the connection.
    session_keepalive  sent when nothing else happened for ``keepalive_timeout_seconds``.
                       Hearing nothing for longer means the connection is dead.
    notification       an event we subscribed to (``payload.subscription.type``,
                       ``payload.event``).
    session_reconnect  Twitch wants us on another server: connect to ``reconnect_url``,
                       wait for its welcome, then close the old connection. Subscriptions
                       move along, so we don't subscribe again.
    revocation         a subscription ended, e.g. because the login lost a permission.
"""

import asyncio
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ValidationError
from websockets.asyncio.client import ClientConnection, connect

logger = logging.getLogger(__name__)

KEEPALIVE_GRACE_SECONDS = 5
"""Extra time on top of Twitch's keepalive timeout before we consider the connection dead."""


class Metadata(BaseModel):
    message_id: str
    message_type: str
    subscription_type: str | None = None


class EventSubMessage(BaseModel):
    metadata: Metadata
    payload: dict[str, Any]


class SubscriptionInfo(BaseModel):
    type: str


class Notification(BaseModel):
    """The payload of a notification. ``event``'s fields depend on the subscription type."""

    subscription: SubscriptionInfo
    event: dict[str, Any]

    @property
    def type(self) -> str:
        return self.subscription.type


class Welcome(BaseModel):
    session_id: str
    keepalive_timeout_seconds: int


class EventSubClosed(ConnectionError):
    """The connection ended or went silent. Reconnecting from scratch is the cure."""


type OnWelcome = Callable[[str], Awaitable[None]]
type OnNotification = Callable[[Notification], Awaitable[None]]


async def run_session(url: str, on_welcome: OnWelcome, on_notification: OnNotification) -> None:
    """Connect and handle messages until the connection fails (raises ``EventSubClosed``).

    ``on_welcome(session_id)`` is called once per session, to subscribe.
    """
    connection, welcome = await _open(url)
    seen: deque[str] = deque(maxlen=200)  # Twitch may deliver a message more than once
    try:
        await on_welcome(welcome.session_id)
        timeout = welcome.keepalive_timeout_seconds + KEEPALIVE_GRACE_SECONDS
        while True:
            message = await _receive(connection, timeout)
            if message.metadata.message_id in seen:
                continue
            seen.append(message.metadata.message_id)

            match message.metadata.message_type:
                case "notification":
                    try:
                        notification = Notification.model_validate(message.payload)
                    except ValidationError as error:
                        logger.error("Malformed EventSub notification: %s", error)
                        continue
                    await on_notification(notification)
                case "session_keepalive":
                    pass
                case "session_reconnect":
                    reconnect_url = message.payload["session"]["reconnect_url"]
                    logger.info("Twitch asked us to reconnect")
                    new_connection, new_welcome = await _open(reconnect_url)
                    await connection.close()
                    connection = new_connection
                    timeout = new_welcome.keepalive_timeout_seconds + KEEPALIVE_GRACE_SECONDS
                case "revocation":
                    subscription = message.payload.get("subscription", {})
                    logger.error(
                        "Twitch ended the %s subscription: %s",
                        subscription.get("type"),
                        subscription.get("status"),
                    )
                case other:
                    logger.debug("Ignoring EventSub message type %s", other)
    finally:
        await connection.close()


async def _open(url: str) -> tuple[ClientConnection, Welcome]:
    connection = await connect(url)
    try:
        message = await _receive(connection, 10)
        if message.metadata.message_type != "session_welcome":
            raise EventSubClosed(f"Expected session_welcome, got {message.metadata.message_type}")
        session = message.payload["session"]
        welcome = Welcome(
            session_id=session["id"],
            keepalive_timeout_seconds=session.get("keepalive_timeout_seconds") or 10,
        )
    except BaseException:
        await connection.close()
        raise
    return connection, welcome


async def _receive(connection: ClientConnection, seconds: float) -> EventSubMessage:
    try:
        async with asyncio.timeout(seconds):
            raw = await connection.recv()
    except TimeoutError:
        raise EventSubClosed(f"No message from Twitch for {seconds:g}s") from None
    return EventSubMessage.model_validate(json.loads(raw))
