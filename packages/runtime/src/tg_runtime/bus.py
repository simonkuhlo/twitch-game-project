"""The event bus: how services talk to each other.

Services depend only on the :class:`EventBus` protocol, never on a concrete bus.
Today the only implementation is :class:`InMemoryBus`; a networked one (e.g. NATS)
could be added later without changing any service.
"""

import asyncio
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


class _InMemorySubscription:
    def __init__(
        self, bus: InMemoryBus, message_type: type[Message], handler: Handler[Message]
    ) -> None:
        self._bus = bus
        self._message_type = message_type
        self._handler = handler

    def cancel(self) -> None:
        self._bus._remove(self._message_type, self._handler)  # pyright: ignore[reportPrivateUsage]


class InMemoryBus:
    """Single-process bus. Handlers for one message run concurrently and are awaited."""

    def __init__(self) -> None:
        self._handlers: dict[type[Message], list[Handler[Message]]] = {}

    async def publish(self, message: Message) -> None:
        handlers = [
            handler
            for message_type in type(message).__mro__
            for handler in self._handlers.get(message_type, [])
        ]
        if not handlers and isinstance(message, Command):
            logger.warning("No handler for command %s", type(message).__name__)

        results = await asyncio.gather(*(h(message) for h in handlers), return_exceptions=True)
        for handler, result in zip(handlers, results, strict=True):
            if isinstance(result, Exception):
                logger.error(
                    "Handler %r failed on %s",
                    handler,
                    type(message).__name__,
                    exc_info=result,
                )

    def subscribe[M: Message](self, message_type: type[M], handler: Handler[M]) -> Subscription:
        handlers = self._handlers.setdefault(message_type, [])
        is_concrete_command = issubclass(message_type, Command) and message_type is not Command
        if is_concrete_command and handlers:
            raise DuplicateCommandHandlerError(
                f"{message_type.__name__} already has a handler; commands have exactly one"
            )
        # Safe: publish only passes instances of message_type (or subclasses) to this handler.
        erased = cast(Handler[Message], handler)
        handlers.append(erased)
        return _InMemorySubscription(self, message_type, erased)

    def _remove(self, message_type: type[Message], handler: Handler[Message]) -> None:
        handlers = self._handlers.get(message_type, [])
        if handler in handlers:
            handlers.remove(handler)
