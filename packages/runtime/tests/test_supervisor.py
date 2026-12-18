import asyncio

import pytest

from tg_contracts import ServiceStateChanged
from tg_runtime import InMemoryBus, Supervisor, UnknownServiceError, run_forever


class Idle:
    def __init__(self, name: str) -> None:
        self.name = name
        self.started = asyncio.Event()
        self.cleaned_up = False

    async def run(self) -> None:
        self.started.set()
        try:
            await run_forever()
        finally:
            self.cleaned_up = True


class Crashing:
    name = "crashing"

    async def run(self) -> None:
        raise RuntimeError("boom")


@pytest.fixture
def bus() -> InMemoryBus:
    return InMemoryBus()


@pytest.fixture
def states(bus: InMemoryBus) -> list[tuple[str, str]]:
    seen: list[tuple[str, str]] = []

    async def record(event: ServiceStateChanged) -> None:
        seen.append((event.service, event.state))

    bus.subscribe(ServiceStateChanged, record)
    return seen


async def test_start_and_stop_runs_cleanup(bus: InMemoryBus, states: list[tuple[str, str]]):
    service = Idle("idle")
    supervisor = Supervisor(bus)
    supervisor.add(service)

    await supervisor.start("idle")
    await service.started.wait()
    assert supervisor.state("idle") == "running"

    await supervisor.stop("idle")
    assert service.cleaned_up
    assert states == [("idle", "running"), ("idle", "stopping"), ("idle", "stopped")]


async def test_start_all_and_stop_all(bus: InMemoryBus):
    supervisor = Supervisor(bus)
    services = [Idle("a"), Idle("b")]
    for service in services:
        supervisor.add(service)

    await supervisor.start_all()
    await asyncio.gather(*(s.started.wait() for s in services))
    await supervisor.stop_all()

    assert all(s.cleaned_up for s in services)
    assert [supervisor.state(n) for n in supervisor.names] == ["stopped", "stopped"]


def watch_failures(bus: InMemoryBus) -> tuple[list[str | None], asyncio.Event]:
    errors: list[str | None] = []
    failed = asyncio.Event()

    async def record(event: ServiceStateChanged) -> None:
        if event.state == "failed":
            errors.append(event.error)
            failed.set()

    bus.subscribe(ServiceStateChanged, record)
    return errors, failed


async def test_crash_is_reported_as_failed(bus: InMemoryBus):
    errors, failed = watch_failures(bus)
    supervisor = Supervisor(bus)
    supervisor.add(Crashing())

    await supervisor.start("crashing")
    await failed.wait()

    assert supervisor.state("crashing") == "failed"
    assert errors == ["RuntimeError: boom"]
    assert supervisor.error("crashing") == "RuntimeError: boom"


async def test_failed_service_can_be_restarted(bus: InMemoryBus):
    _, failed = watch_failures(bus)
    supervisor = Supervisor(bus)
    supervisor.add(Crashing())
    await supervisor.start("crashing")
    await failed.wait()

    await supervisor.start("crashing")

    assert supervisor.state("crashing") == "running"  # until the task runs again
    assert supervisor.error("crashing") is None, "only failed services report an error"


def test_duplicate_and_unknown_names(bus: InMemoryBus):
    supervisor = Supervisor(bus)
    supervisor.add(Idle("a"))
    with pytest.raises(ValueError, match="already registered"):
        supervisor.add(Idle("a"))
    with pytest.raises(UnknownServiceError):
        supervisor.state("missing")
