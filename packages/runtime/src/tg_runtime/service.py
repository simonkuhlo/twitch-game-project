"""Service lifecycle: what the manager starts and stops.

A service is anything with a ``name`` and an async ``run()`` that keeps running until it is
cancelled. Setup goes at the start of ``run()``, cleanup in a ``finally`` block. That keeps
each service's lifecycle in one readable function instead of separate start/stop methods
that have to share state.
"""

import asyncio
import logging
from typing import NoReturn, Protocol

from tg_contracts import ServiceState, ServiceStateChanged
from tg_runtime.bus import EventBus
from tg_runtime.logs import bind_log_context

logger = logging.getLogger(__name__)


class Service(Protocol):
    @property
    def name(self) -> str: ...

    async def run(self) -> None:
        """Run until cancelled. Raising an exception marks the service as failed."""
        ...


async def run_forever() -> NoReturn:
    """Await this at the end of ``run()`` when the service only reacts to bus messages."""
    await asyncio.Event().wait()
    raise AssertionError("unreachable")


class UnknownServiceError(KeyError):
    pass


class Supervisor:
    """Starts and stops services as asyncio tasks and publishes their state changes."""

    def __init__(self, bus: EventBus) -> None:
        self._bus = bus
        self._services: dict[str, Service] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._states: dict[str, ServiceState] = {}
        self._errors: dict[str, str] = {}

    def add(self, service: Service) -> None:
        if service.name in self._services:
            raise ValueError(f"A service named {service.name!r} is already registered")
        self._services[service.name] = service
        self._states[service.name] = "stopped"

    @property
    def names(self) -> list[str]:
        return list(self._services)

    def state(self, name: str) -> ServiceState:
        self._require(name)
        return self._states[name]

    def error(self, name: str) -> str | None:
        """Why the service failed, while its state is ``failed``."""
        self._require(name)
        return self._errors.get(name) if self._states[name] == "failed" else None

    async def start(self, name: str) -> None:
        service = self._require(name)
        if self._states[name] == "running":
            return
        await self._set_state(name, "running")
        self._tasks[name] = asyncio.create_task(self._run(service), name=f"service:{name}")

    async def stop(self, name: str) -> None:
        self._require(name)
        task = self._tasks.pop(name, None)
        if task is None or task.done():
            if self._states[name] == "running":
                await self._set_state(name, "stopped")
            return
        await self._set_state(name, "stopping")
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await self._set_state(name, "stopped")

    async def start_all(self) -> None:
        for name in self._services:
            await self.start(name)

    async def stop_all(self) -> None:
        for name in reversed(self._services):
            await self.stop(name)

    async def _run(self, service: Service) -> None:
        # The task has its own copy of the context: every line the service logs, also in
        # tasks it creates and bus handlers it subscribes, carries service=<name>.
        bind_log_context(service=service.name)
        try:
            await service.run()
        except asyncio.CancelledError:
            raise
        except Exception as error:
            logger.exception("Service %s failed", service.name)
            await self._set_state(service.name, "failed", error=f"{type(error).__name__}: {error}")
        else:
            logger.warning("Service %s exited on its own", service.name)
            await self._set_state(service.name, "stopped")

    async def _set_state(self, name: str, state: ServiceState, error: str | None = None) -> None:
        self._states[name] = state
        if error is not None:
            self._errors[name] = error
        logger.info("Service %s: %s", name, state)
        await self._bus.publish(ServiceStateChanged(service=name, state=state, error=error))

    def _require(self, name: str) -> Service:
        try:
            return self._services[name]
        except KeyError:
            raise UnknownServiceError(name) from None
