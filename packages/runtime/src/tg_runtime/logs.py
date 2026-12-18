"""Structured logging on top of the standard library.

A log line has a human-readable message plus **fields**: key/value pairs a program can
filter on (``service=twitch redemption=abc123``). Fields come from two places:

- the **log context**, a :class:`contextvars.ContextVar` that follows the code through
  ``await``\\s and into tasks it creates. The supervisor puts ``service`` there for each
  service's task, the bus runs each handler in its subscriber's context, and code adds more
  around a piece of work::

      with log_context(action=event.action, viewer=event.viewer.login):
          await handler(event)  # every line logged in here carries both fields

- the log call itself: ``logger.info("Disabled reward", extra=log_fields(reward=title))``.

:class:`ConsoleFormatter` renders them as ``key=value`` after the message,
:class:`JsonFormatter` as one JSON object per line (for files and tools).
"""

import json
import logging
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime
from types import MappingProxyType
from typing import Any

type LogValue = str | int | float | bool | None

_FIELDS_ATTRIBUTE = "tg_fields"
_context: ContextVar[Mapping[str, LogValue]] = ContextVar(
    "tg_log_context", default=MappingProxyType({})
)


@contextmanager
def log_context(**fields: LogValue) -> Generator[None]:
    """Add ``fields`` to every line logged inside the ``with`` block (and its tasks)."""
    token = _context.set({**_context.get(), **fields})
    try:
        yield
    finally:
        _context.reset(token)


def bind_log_context(**fields: LogValue) -> None:
    """Add ``fields`` to the current context for good. Meant for the start of a task, whose
    context is its own copy, so the fields end with the task."""
    _context.set({**_context.get(), **fields})


def log_fields(**fields: LogValue) -> dict[str, Any]:
    """Fields for one log call: ``logger.info("...", extra=log_fields(key=value))``."""
    return {_FIELDS_ATTRIBUTE: fields}


class ContextFilter(logging.Filter):
    """Stores the log context on each record when it is created, before it can change.

    Attach it to every handler: handlers run in the thread and context of the log call,
    so this is the moment the context is right.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        own: Mapping[str, LogValue] = getattr(record, _FIELDS_ATTRIBUTE, {})
        setattr(record, _FIELDS_ATTRIBUTE, {**_context.get(), **own})
        return True


def record_fields(record: logging.LogRecord) -> dict[str, LogValue]:
    """All fields of a record (context and call), without ``None`` values."""
    fields: Mapping[str, LogValue] = getattr(record, _FIELDS_ATTRIBUTE, None) or _context.get()
    return {key: value for key, value in fields.items() if value is not None}


class ConsoleFormatter(logging.Formatter):
    """``12:00:01 INFO    tg_game.host: Scene 'Lobby' activates scenario 'lobby'  service=game``"""

    def __init__(self) -> None:
        super().__init__("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S")

    def formatMessage(self, record: logging.LogRecord) -> str:
        line = super().formatMessage(record)
        fields = record_fields(record)
        if not fields:
            return line
        return line + "  " + " ".join(f"{k}={_console_value(v)}" for k, v in fields.items())


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, message, fields, exception."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        fields = record_fields(record)
        if fields:
            entry["fields"] = fields
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False, default=str)


def _console_value(value: LogValue) -> str:
    text = str(value)
    return json.dumps(text, ensure_ascii=False) if not text or " " in text else text
