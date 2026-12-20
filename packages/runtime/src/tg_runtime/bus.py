"""The event bus: how services talk to each other.

Services depend only on the :class:`EventBus` protocol, never on a concrete bus.
Today the only implementation is :class:`InMemoryBus`; a networked one (e.g. NATS)
could be added later without changing any service.
"""

import asyncio
import contextvars
import logging
from collections.abc import Awaitable, Callable
from typing import Protocol, cast

from tg_contracts import Command, Message

logger = logging.getLogger(__name__)

type Handler[M: Message] = Callable[[M], Awaitable[None]]


class Subscription(Protocol):
    """Handle returned by :meth:`EventBus.subscribe`."""

    def cancel(self) -> None:
        """Stop receiving messages. Calling it twice is harmless."""
        ...


class EventBus(Protocol):
    async def publish(self, message: Message) -> None:
        """Deliver ``message`` to every handler subscribed to its type or a base type.

        A failing handler never affects the publisher or other handlers.
        """
        ...

    def subscribe[M: Message](self, message_type: type[M], handler: Handler[M]) -> Subscription:
        """Call ``handler`` for every published message that is an instance of ``message_type``.

        Subscribing to a base type (e.g. ``Event``) receives all of its subclasses.
        """
        ...


class DuplicateCommandHandlerError(Exception):
    """Raised when a second handler subscribes to the same concrete command type."""


class _Entry:
    """One subscription: the handler and the context it runs in."""

    def __init__(self, handler: Handler[Message], context: contextvars.Context) -> None:
        self.handler = handler
        self.context = context


class _InMemorySubscription:
    def __init__(self, bus: InMemoryBus, message_type: type[Message], entry: _Entry) -> None:
        self._bus = bus
        self._message_type = message_type
        self._entry = entry

    def cancel(self) -> None:
        self._bus._remove(self._message_type, self._entry)  # pyright: ignore[reportPrivateUsage]


class InMemoryBus:
    """Single-process bus. Handlers for one message run concurrently and are awaited.

    Each handler runs as a task in a copy of the :mod:`contextvars` context its subscriber
    had when subscribing, not in the publisher's. So a handler's log lines carry its own
    service's log context (see :mod:`tg_runtime.logs`), not the publisher's.
    """

    def __init__(self) -> None:
        self._entries: dict[type[Message], list[_Entry]] = {}

    async def publish(self, message: Message) -> None:
        entries = [
            entry
            for message_type in type(message).__mro__
            for entry in self._entries.get(message_type, [])
        ]
        if not entries and isinstance(message, Command):
            logger.warning("No handler for command %s", type(message).__name__)

        tasks = [
            asyncio.create_task(_call(entry.handler, message), context=entry.context.copy())
            for entry in entries
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for entry, result in zip(entries, results, strict=True):
            if isinstance(result, Exception):
                logger.error(
                    "Handler %r failed on %s",
                    entry.handler,
                    type(message).__name__,
                    exc_info=result,
                )

    def subscribe[M: Message](self, message_type: type[M], handler: Handler[M]) -> Subscription:
        entries = self._entries.setdefault(message_type, [])
        is_concrete_command = issubclass(message_type, Command) and message_type is not Command
        if is_concrete_command and entries:
            raise DuplicateCommandHandlerError(
                f"{message_type.__name__} already has a handler; commands have exactly one"
            )
        # Safe: publish only passes instances of message_type (or subclasses) to this handler.
        erased = cast(Handler[Message], handler)
        entry = _Entry(erased, contextvars.copy_context())
        entries.append(entry)
        return _InMemorySubscription(self, message_type, entry)

    def _remove(self, message_type: type[Message], entry: _Entry) -> None:
        entries = self._entries.get(message_type, [])
        if entry in entries:
            entries.remove(entry)


async def _call(handler: Handler[Message], message: Message) -> None:
    await handler(message)  # create_task needs a coroutine; a handler returns any awaitable


class NoReplyError(RuntimeError):
    """Nobody answered a request (e.g. the service that owns the answer isn't running)."""


async def request[R: Message](
    bus: EventBus, message: Message, reply_type: type[R], *, reply_within: float = 10.0
) -> R:
    """Publish ``message`` and return the first ``reply_type`` whose ``request_id`` is its
    ``message_id``. Raises :class:`NoReplyError` if none has arrived ``reply_within`` seconds
    after the publish (handlers that answer at once have run by then)."""
    loop = asyncio.get_running_loop()
    answer: asyncio.Future[R] = loop.create_future()

    async def on_reply(reply: R) -> None:
        if getattr(reply, "request_id", None) == message.message_id and not answer.done():
            answer.set_result(reply)

    subscription = bus.subscribe(reply_type, on_reply)
    try:
        await bus.publish(message)
        async with asyncio.timeout(reply_within):
            return await answer
    except TimeoutError:
        raise NoReplyError(f"No answer to {type(message).__name__}") from None
    finally:
        subscription.cancel()
