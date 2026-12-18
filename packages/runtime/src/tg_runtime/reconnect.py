"""Reconnecting with exponential backoff, and telling everyone about the connection.

When a connection fails, trying again right away usually fails again and, if many clients
do it, hammers the server. **Exponential backoff** waits longer after each failure
(1 s, 2 s, 4 s, ... up to a maximum) and starts over once a connection worked. A little
random **jitter** keeps clients that failed together from retrying in lockstep.
"""

import asyncio
import logging
import random
import time

from tg_contracts import ConnectionStateChanged
from tg_runtime.bus import EventBus
from tg_runtime.logs import log_fields

logger = logging.getLogger(__name__)


class Backoff:
    """Delays between attempts: ``initial``, then times ``factor`` each failure, capped."""

    def __init__(
        self, initial: float, maximum: float, *, factor: float = 2.0, jitter: float = 0.1
    ) -> None:
        self.initial = initial
        self.maximum = max(initial, maximum)
        self._factor = factor
        self._jitter = jitter
        self._next = initial

    def next_delay(self) -> float:
        """The delay before the next attempt (and grow the one after it)."""
        delay = self._next * (1 + random.uniform(-self._jitter, self._jitter))
        self._next = min(self._next * self._factor, self.maximum)
        return delay

    def reset(self) -> None:
        """A connection worked: the next failure starts with ``initial`` again."""
        self._next = self.initial


class ConnectionMonitor:
    """Tracks one connection of a service: publishes its state, backs off, logs outages.

    Usage, in a reconnect loop::

        try:
            ...connect...
            await monitor.connected()
            ...use the connection until it fails...
        except SomeNetworkError as error:
            await monitor.failed(str(error))  # waits before returning
    """

    def __init__(self, bus: EventBus, service: str, target: str, backoff: Backoff) -> None:
        self._bus = bus
        self._service = service
        self.target = target
        self._backoff = backoff
        self.is_connected = False
        self._down_since: float | None = None
        self._failures = 0

    async def connected(self) -> None:
        if self._down_since is not None:
            logger.info(
                "Reconnected to %s after %.0fs",
                self.target,
                time.monotonic() - self._down_since,
                extra=log_fields(target=self.target, attempts=self._failures),
            )
        self.is_connected = True
        self._down_since = None
        self._failures = 0
        self._backoff.reset()
        await self._publish(
            ConnectionStateChanged(service=self._service, target=self.target, state="connected")
        )

    async def failed(self, detail: str) -> None:
        """Report the failure, then wait until the next attempt is due."""
        delay = self._backoff.next_delay()
        was_connected = self.is_connected
        self.is_connected = False
        self._failures += 1
        if self._down_since is None:
            self._down_since = time.monotonic()
        if was_connected or self._failures == 1:
            # Warn once per outage; the retries are DEBUG (and visible in the manager UI).
            logger.warning(
                "%s %s (%s); retrying with backoff up to %gs",
                "Lost connection to" if was_connected else "Can't connect to",
                self.target,
                detail,
                self._backoff.maximum,
                extra=log_fields(target=self.target),
            )
        else:
            logger.debug(
                "Still can't connect to %s (%s); next attempt in %.1fs",
                self.target,
                detail,
                delay,
                extra=log_fields(target=self.target, attempts=self._failures),
            )
        await self._publish(
            ConnectionStateChanged(
                service=self._service,
                target=self.target,
                state="disconnected",
                detail=detail,
                retry_in_seconds=round(delay, 1),
            )
        )
        await asyncio.sleep(delay)

    async def _publish(self, event: ConnectionStateChanged) -> None:
        await self._bus.publish(event)
