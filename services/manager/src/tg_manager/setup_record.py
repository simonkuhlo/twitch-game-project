"""Remembers that the guided setup was finished or dismissed, in ``<data_dir>/setup.json``."""

import json
from datetime import UTC, datetime
from pathlib import Path

from tg_manager.system import AppSettings
from tg_runtime import ConfigError, ConfigStore

FILE_NAME = "setup.json"


class SetupRecord:
    def __init__(self, store: ConfigStore) -> None:
        self._store = store

    def _path(self) -> Path:
        return self._store.load("app", AppSettings).storage.data_dir / FILE_NAME

    def is_finished(self) -> bool:
        try:
            return self._path().is_file()
        except ConfigError:
            return True  # the configuration has to be fixed first; the setup would only confuse

    def finish(self) -> None:
        path = self._path()
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {"finished_at": datetime.now(UTC).isoformat()}
        path.write_text(json.dumps(record) + "\n", encoding="utf-8")
