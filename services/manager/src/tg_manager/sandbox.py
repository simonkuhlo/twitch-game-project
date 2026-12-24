"""``tgame sandbox``: a second, harmless instance next to a running game.

It runs on a copy of the configuration in a temporary folder, without the ``*.local.toml``
files and without the ``TGAME_*`` variables of the terminal. What keeps it harmless (its own
ports and data folder, Twitch and OBS off, only this computer) is set in the environment layer
of its configuration, which wins over every file: the settings page can't change it either.

The features start with their demo data (``FeatureDefinition.demo``), or with a copy of the
real data. Logins aren't copied. Everything is deleted when the sandbox ends.
"""

import json
import logging
import shutil
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, JsonValue

from tg_manager.manager import Manager, ManagerSettings, SandboxSettings
from tg_manager.setup_record import SetupRecord
from tg_manager.system import AppSettings
from tg_runtime import (
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    discover_features,
)

logger = logging.getLogger(__name__)

HOST = "127.0.0.1"


@dataclass(frozen=True)
class Sandbox:
    """A prepared sandbox: what to start the manager with."""

    config_dir: Path
    environ: dict[str, str]
    settings: ManagerSettings
    available: Mapping[str, FeatureDefinition[Any]]

    def manager(self) -> Manager:
        return Manager(
            self.config_dir,
            self.settings,
            environ=self.environ,
            available=self.available,
            sandbox=True,
        )


async def prepare_sandbox(
    folder: Path,
    config_dir: Path,
    *,
    real_data: bool = False,
    environ: Mapping[str, str] | None = None,
    available: Mapping[str, FeatureDefinition[Any]] | None = None,
) -> Sandbox:
    """Set up a sandbox in the empty ``folder``. Only reads ``config_dir`` and the real data.

    ``environ`` (default: the process's) only helps to find the real data."""
    available = discover_features() if available is None else available
    config, data = folder / "config", folder / "data"
    _copy_config(config_dir, config)
    ports = ConfigStore(config, environ={}).load("manager", ManagerSettings).sandbox
    variables = _environ(ports, data)
    store = ConfigStore(config, environ=variables)
    enabled = [
        available[key]
        for key in store.load("app", AppSettings).features.enabled
        if key in available  # an unknown one is reported when the system is built
    ]
    data.mkdir()
    if real_data:
        # Where the game itself keeps it, so with every layer of its configuration.
        real = ConfigStore(config_dir, environ=environ).load("app", AppSettings).storage.data_dir
        for definition in enabled:
            _copy_data(definition.key, real, data)
    else:
        for definition in enabled:
            await _add_demo(definition, store, data)
    SetupRecord(store).finish()  # most of the guided setup can't be done in a sandbox
    settings = store.load("manager", ManagerSettings)
    return Sandbox(config, variables, settings, available)


def _copy_config(source: Path, target: Path) -> None:
    if source.is_dir():
        shutil.copytree(source, target, ignore=shutil.ignore_patterns("*.local.toml"))
    else:  # every file is optional, so no folder means the defaults
        target.mkdir()


def _environ(ports: SandboxSettings, data: Path) -> dict[str, str]:
    fixed: dict[str, dict[str, JsonValue]] = {
        "app": {"storage__data_dir": data.as_posix()},
        "manager": {
            "host": HOST,
            "port": ports.manager_port,
            "open_browser": "never",
            "autostart": True,
            "log__file": "",
        },
        "overlay": {"host": HOST, "port": ports.overlay_port},
        "web": {
            "enabled": True,
            "host": HOST,
            "port": ports.web_port,
            "public_url": "",
            "dev_login": True,
            "admins": [f"dev-{ports.admin}"],
            "admin_from_internet": False,
            "cookie_prefix": "tgame_sandbox",
        },
        "obs": {"enabled": False},
        "twitch": {
            "enabled": False,
            "client_id": "",
            "token_file": (data / "twitch-token.json").as_posix(),
            "state_file": (data / "twitch.sqlite3").as_posix(),
        },
    }
    return {
        # JSON texts, numbers, booleans and lists are TOML too.
        f"TGAME_{section}__{key}".upper(): json.dumps(value, ensure_ascii=False)
        for section, values in fixed.items()
        for key, value in values.items()
    }


async def _add_demo[S: BaseModel](
    definition: FeatureDefinition[S], store: ConfigStore, data_dir: Path
) -> None:
    config_file = store.path_of(f"features/{definition.key}")
    config_file.unlink(missing_ok=True)  # the streamer's settings may need the real data
    demo = definition.demo
    if demo is None:
        return
    config_file.parent.mkdir(exist_ok=True)
    shutil.copyfile(demo.config, config_file)
    if demo.files is not None:
        shutil.copytree(demo.files, data_dir / definition.key)
    if demo.fill is not None:
        feature = definition.load(store, data_dir=data_dir)
        ctx = FeatureContext(feature, InMemoryBus(), data_dir=data_dir)
        try:
            await demo.fill(ctx)
        finally:
            await ctx.close()


def _copy_data(key: str, source: Path, target: Path) -> None:
    """The feature's database and files. The game may be running and writing to them."""
    database = source / f"{key}.sqlite3"
    if database.is_file():
        uri = f"{database.resolve().as_uri()}?mode=ro"
        with (
            closing(sqlite3.connect(uri, uri=True)) as original,
            closing(sqlite3.connect(target / database.name)) as copy,
        ):
            original.backup(copy)
    if (source / key).is_dir():
        shutil.copytree(source / key, target / key)
    if not database.is_file() and not (source / key).is_dir():
        logger.warning("There is no data of the feature %s in %s", key, source)
