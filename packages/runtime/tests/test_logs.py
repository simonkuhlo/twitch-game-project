import asyncio
import json
import logging

import pytest

from tg_contracts import Event
from tg_runtime import (
    ConsoleFormatter,
    ContextFilter,
    InMemoryBus,
    JsonFormatter,
    Supervisor,
    bind_log_context,
    log_context,
    log_fields,
    run_forever,
)

logger = logging.getLogger("test.logs")


class Ping(Event):
    pass


class Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.addFilter(ContextFilter())
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def lines(self, formatter: logging.Formatter) -> list[str]:
        return [formatter.format(r) for r in self.records]


@pytest.fixture
def collected():
    handler = Collect()
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    yield handler
    logger.removeHandler(handler)


def test_context_and_call_fields_end_up_in_json(collected: Collect):
    with log_context(service="game", action="looter.open_chest"):
        logger.info("Handled %s", "it", extra=log_fields(viewer="alice", missing=None))
    logger.info("Outside")

    first, second = (json.loads(line) for line in collected.lines(JsonFormatter()))
    assert first["message"] == "Handled it"
    assert first["level"] == "INFO"
    assert first["fields"] == {"service": "game", "action": "looter.open_chest", "viewer": "alice"}
    assert "fields" not in second


def test_console_lines_show_fields_after_the_message(collected: Collect):
    with log_context(service="twitch"):
        logger.warning("Lost connection", extra=log_fields(detail="timed out"))
    (line,) = collected.lines(ConsoleFormatter())
    assert line.endswith('test.logs: Lost connection  service=twitch detail="timed out"')


def test_exceptions_are_in_the_json(collected: Collect):
    try:
        raise ValueError("boom")
    except ValueError:
        logger.exception("Failed")
    (line,) = collected.lines(JsonFormatter())
    assert "ValueError: boom" in json.loads(line)["exception"]


async def test_bus_handlers_log_in_their_subscribers_context(collected: Collect):
    bus = InMemoryBus()

    async def handler(_: Ping) -> None:
        logger.info("Handling ping")

    async def subscribe_as_game() -> None:
        bind_log_context(service="game")
        bus.subscribe(Ping, handler)

    await asyncio.create_task(subscribe_as_game())
    with log_context(service="twitch"):
        await bus.publish(Ping())

    (line,) = collected.lines(JsonFormatter())
    assert json.loads(line)["fields"] == {"service": "game"}


async def test_supervisor_tags_each_service(collected: Collect):
    class Quiet:
        name = "quiet"

        async def run(self) -> None:
            logger.info("Started")
            await run_forever()

    supervisor = Supervisor(InMemoryBus())
    supervisor.add(Quiet())
    await supervisor.start("quiet")
    await asyncio.sleep(0)
    await supervisor.stop("quiet")

    started = [json.loads(line) for line in collected.lines(JsonFormatter())]
    assert started == [
        {
            "time": started[0]["time"],
            "level": "INFO",
            "logger": "test.logs",
            "message": "Started",
            "fields": {"service": "quiet"},
        }
    ]
