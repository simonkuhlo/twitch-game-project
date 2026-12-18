import json
import logging
from pathlib import Path

from tg_manager import logs
from tg_manager.manager import LogSettings
from tg_runtime import log_context


def test_log_file_gets_json_lines_with_fields(tmp_path: Path):
    path = tmp_path / "logs" / "tgame.jsonl"
    logs.apply_settings(LogSettings(file=path, file_level="INFO"), verbose=False)
    try:
        with log_context(service="game"):
            logging.getLogger("test.setup").info("Hello %s", "file")
        logging.getLogger("test.setup").debug("Below the file level")
    finally:
        logs.apply_settings(LogSettings(file=None), verbose=False)  # closes the file

    [line] = path.read_text(encoding="utf-8").splitlines()
    entry = json.loads(line)
    assert entry["message"] == "Hello file"
    assert entry["fields"] == {"service": "game"}


def test_empty_file_setting_means_no_file():
    assert LogSettings.model_validate({"file": ""}).file is None
