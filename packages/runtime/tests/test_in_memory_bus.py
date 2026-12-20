import logging
from uuid import UUID, uuid4

import pytest

from tg_contracts import Command, Event, Message
from tg_runtime import DuplicateCommandHandlerError, InMemoryBus, NoReplyError, request


class ChestOpened(Event):
    viewer: str


class SceneChanged(Event):
    scene: str


class SetRewardEnabled(Command):
    enabled: bool


@pytest.fixture
def bus() -> InMemoryBus:
    return InMemoryBus()


async def test_delivers_only_matching_type(bus: InMemoryBus):
    received: list[ChestOpened] = []

    async def on_chest(event: ChestOpened) -> None:
        received.append(event)

    bus.subscribe(ChestOpened, on_chest)
    await bus.publish(SceneChanged(scene="Lobby"))
    await bus.publish(ChestOpened(viewer="alice"))

    assert [e.viewer for e in received] == ["alice"]


async def test_base_type_subscription_receives_subclasses(bus: InMemoryBus):
    received: list[Message] = []

    async def log_all(event: Event) -> None:
        received.append(event)

    bus.subscribe(Event, log_all)
    await bus.publish(ChestOpened(viewer="alice"))
    await bus.publish(SceneChanged(scene="Lobby"))
    await bus.publish(SetRewardEnabled(enabled=True))  # a Command, not an Event

    assert [type(m) for m in received] == [ChestOpened, SceneChanged]


async def test_cancelled_subscription_stops_delivery(bus: InMemoryBus):
    received: list[ChestOpened] = []

    async def on_chest(event: ChestOpened) -> None:
        received.append(event)

    subscription = bus.subscribe(ChestOpened, on_chest)
    subscription.cancel()
    subscription.cancel()  # idempotent
    await bus.publish(ChestOpened(viewer="alice"))

    assert received == []


async def test_failing_handler_does_not_affect_others(
    bus: InMemoryBus, caplog: pytest.LogCaptureFixture
):
    received: list[ChestOpened] = []

    async def broken(event: ChestOpened) -> None:
        raise RuntimeError("boom")

    async def working(event: ChestOpened) -> None:
        received.append(event)

    bus.subscribe(ChestOpened, broken)
    bus.subscribe(ChestOpened, working)
    with caplog.at_level(logging.ERROR):
        await bus.publish(ChestOpened(viewer="alice"))

    assert len(received) == 1
    assert "boom" in caplog.text


async def test_command_allows_only_one_handler(bus: InMemoryBus):
    async def handler(command: SetRewardEnabled) -> None: ...

    bus.subscribe(SetRewardEnabled, handler)
    with pytest.raises(DuplicateCommandHandlerError):
        bus.subscribe(SetRewardEnabled, handler)


async def test_unhandled_command_logs_warning(bus: InMemoryBus, caplog: pytest.LogCaptureFixture):
    with caplog.at_level(logging.WARNING):
        await bus.publish(SetRewardEnabled(enabled=True))

    assert "No handler for command SetRewardEnabled" in caplog.text


class Ping(Command):
    pass


class Pong(Event):
    request_id: UUID


async def test_request_returns_the_matching_reply():
    bus = InMemoryBus()

    async def answer(ping: Ping) -> None:
        await bus.publish(Pong(request_id=uuid4()))  # someone else's reply: ignored
        await bus.publish(Pong(request_id=ping.message_id))

    bus.subscribe(Ping, answer)
    ping = Ping()
    reply = await request(bus, ping, Pong)
    assert reply.request_id == ping.message_id


async def test_request_without_an_answer_raises():
    with pytest.raises(NoReplyError):
        await request(InMemoryBus(), Ping(), Pong, reply_within=0.01)
