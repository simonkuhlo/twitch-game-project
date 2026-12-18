"""Where log lines go: the console, a rotating JSON-lines file, and the manager UI.

Formatting and the log context live in :mod:`tg_runtime.logs`; this module only decides
the handlers, which is the composition root's job.
"""

import logging
import logging.handlers

from tg_manager.manager import LogSettings
from tg_runtime import ConsoleFormatter, ContextFilter, JsonFormatter

_console: logging.Handler | None = None
_file: logging.Handler | None = None


def setup_console(*, verbose: bool) -> None:
    """Log to stderr. Called first, so errors while reading the config are visible."""
    global _console
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # handlers filter by their own level
    if _console is None:
        _console = logging.StreamHandler()
        _console.setFormatter(ConsoleFormatter())
        _console.addFilter(ContextFilter())
        root.addHandler(_console)
    _console.setLevel(logging.DEBUG if verbose else logging.INFO)
    for noisy in ("websockets", "httpcore", "httpx", "httpx2", "uvicorn.error"):
        logging.getLogger(noisy).setLevel(logging.INFO)


def apply_settings(settings: LogSettings, *, verbose: bool) -> None:
    """Use the levels and the log file from ``config/manager.toml``."""
    global _file
    if _console is not None:
        _console.setLevel(logging.DEBUG if verbose else settings.level)
    root = logging.getLogger()
    root.setLevel(logging.DEBUG)  # handlers filter by their own level
    if _file is not None:
        root.removeHandler(_file)
        _file.close()
        _file = None
    if settings.file is None:
        return
    settings.file.parent.mkdir(parents=True, exist_ok=True)
    _file = logging.handlers.RotatingFileHandler(
        settings.file,
        maxBytes=int(settings.file_max_mb * 1024 * 1024),
        backupCount=settings.file_backups,
        encoding="utf-8",
    )
    _file.setLevel(settings.file_level)
    _file.setFormatter(JsonFormatter())
    _file.addFilter(ContextFilter())
    root.addHandler(_file)
