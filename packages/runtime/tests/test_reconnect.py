import pytest

from tg_contracts import ConnectionStateChanged
from tg_runtime import Backoff, ConnectionMonitor, InMemoryBus


def test_backoff_doubles_up_to_the_maximum_and_resets():
    backoff = Backoff(1, 5, jitter=0)
    assert [backoff.next_delay() for _ in range(5)] == [1, 2, 4, 5, 5]
    backoff.reset()
    assert backoff.next_delay() == 1


def test_backoff_jitter_stays_close():
    backoff = Backoff(10, 10, jitter=0.1)
    assert all(9 <= backoff.next_delay() <= 11 for _ in range(100))


async def test_monitor_publishes_states_and_backs_off(monkeypatch: pytest.MonkeyPatch):
    waited: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        waited.append(seconds)

    monkeypatch.setattr("tg_runtime.reconnect.asyncio.sleep", fake_sleep)
    bus = InMemoryBus()
    events: list[ConnectionStateChanged] = []

    async def record(event: ConnectionStateChanged) -> None:
        events.append(event)

    bus.subscribe(ConnectionStateChanged, record)
    monitor = ConnectionMonitor(bus, "svc", "Somewhere", Backoff(1, 4, jitter=0))

    await monitor.failed("refused")
    await monitor.failed("refused")
    await monitor.connected()
    await monitor.failed("closed")

    assert waited == [1, 2, 1]  # back to the initial delay after a success
    assert [(e.state, e.detail, e.retry_in_seconds) for e in events] == [
        ("disconnected", "refused", 1),
        ("disconnected", "refused", 2),
        ("connected", None, None),
        ("disconnected", "closed", 1),
    ]
    assert {(e.service, e.target) for e in events} == {("svc", "Somewhere")}
