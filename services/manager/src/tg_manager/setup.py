"""The guided setup: what the manager's setup page (``/setup``) can look up and change.

Whether a step is done is never stored: the page sees it in the state of the running system
(connections, the signed-in account, open overlay pages). Only that the streamer finished or
dismissed the setup is remembered, in ``<data_dir>/setup.json``.

Every change is saved like on the settings page (checked with the whole system first) and
then applied by a restart of the system. The one exception to "the UI never writes secrets"
is the OBS password, which goes into the git-ignored ``obs.local.toml``.
"""

import asyncio
import logging
from collections.abc import Mapping

from pydantic import JsonValue, SecretStr

from tg_game import ScenariosSettings, WebSettings
from tg_manager.api import ObsSetup, ObsSetupRequest, SetupDetails, TwitchSetup
from tg_manager.config_editor import ConfigPath
from tg_manager.manager import Manager, NoSystemError
from tg_obs_gateway import (
    ObsScenes,
    ObsSettings,
    OverlayOutcome,
    add_overlay,
    list_scenes,
)
from tg_runtime import is_loopback
from tg_twitch_gateway import SHARED_CLIENT_ID, TwitchSettings, forget_login

logger = logging.getLogger(__name__)

LOGIN_CALLBACK = "/login/callback"


class SetupError(Exception):
    """The step can't be carried out. The message is meant for the streamer."""


class Setup:
    """The steps' actions. Raises :class:`SetupError`, ``SaveRejectedError``, ``ConfigError``
    or the errors of :mod:`tg_obs_gateway`."""

    def __init__(self, manager: Manager) -> None:
        self._manager = manager

    def details(self) -> SetupDetails:
        store = self._manager.store
        obs = store.load("obs", ObsSettings)
        twitch = store.load("twitch", TwitchSettings)
        web = store.load("web", WebSettings)
        scenarios = store.load("scenarios", ScenariosSettings)
        addresses = [f"http://localhost:{web.port}"]
        if web.public_url is not None:
            addresses.append(web.public_url)
        return SetupDetails(
            obs=ObsSetup(
                enabled=obs.enabled,
                host=obs.host,
                port=obs.port,
                has_password=obs.password is not None,
            ),
            scenarios={name: s.scenes for name, s in scenarios.scenarios.items()},
            fallback=scenarios.fallback,
            twitch=TwitchSetup(
                enabled=twitch.enabled,
                client_id=twitch.client_id,
                shared_client_id=SHARED_CLIENT_ID,
                redirect_urls=[f"{address}{LOGIN_CALLBACK}" for address in addresses],
            ),
        )

    # --- OBS -----------------------------------------------------------------------------

    async def connect_obs(self, request: ObsSetupRequest) -> ObsScenes:
        """Try the connection; save it only if it works."""
        saved = self._manager.store.load("obs", ObsSettings)
        password = SecretStr(request.password) if request.password else saved.password
        tried = saved.model_copy(
            update={"host": request.host, "port": request.port, "password": password}
        )
        scenes = await list_scenes(tried)
        values: dict[ConfigPath, JsonValue] = {
            ("enabled",): True,
            ("host",): request.host,
            ("port",): request.port,
        }
        if request.password:
            values[("password",)] = request.password
        await self._save("obs", values, service="obs")
        return scenes

    async def scenes(self) -> ObsScenes:
        return await list_scenes(self._manager.store.load("obs", ObsSettings))

    async def choose_scenes(self, scenario: str, scenes: list[str]) -> None:
        """The scenes in which ``scenario`` is active."""
        self._require_scenario(scenario)
        await self._save("scenarios", {("scenarios", scenario, "scenes"): list(scenes)})

    async def choose_fallback(self, scenario: str | None) -> None:
        """The scenario that is active in all other scenes, and without OBS."""
        if scenario is not None:
            self._require_scenario(scenario)
        await self._save("scenarios", {("fallback",): scenario})

    def _require_scenario(self, name: str) -> None:
        if name not in self._manager.store.load("scenarios", ScenariosSettings).scenarios:
            raise SetupError(f"There is no scenario {name!r}")

    async def add_overlay(self, scene: str) -> OverlayOutcome:
        system = self._manager.system
        if system is None:
            raise NoSystemError("The system isn't running")
        obs = self._manager.store.load("obs", ObsSettings)
        overlay = system.overlay
        port = overlay.bound_port or overlay.settings.port
        if not is_loopback(obs.host):
            raise SetupError(
                "OBS runs on another computer: add the Browser Source by hand, with an address "
                "of this computer that OBS can reach"
            )
        outcome = await add_overlay(obs, scene=scene, url=f"http://127.0.0.1:{port}/")
        logger.info("Overlay in OBS scene %r: %s", scene, outcome)
        return outcome

    # --- Twitch --------------------------------------------------------------------------

    async def connect_twitch(self, client_id: str | None) -> None:
        """Switch Twitch on, with another application if ``client_id`` is given."""
        values: dict[ConfigPath, JsonValue] = {("enabled",): True}
        if client_id is not None:
            values[("client_id",)] = client_id
        elif not self._manager.store.load("twitch", TwitchSettings).client_id:
            raise SetupError("Enter the client ID of your Twitch application")
        await self._save("twitch", values, service="twitch")

    async def change_account(self) -> None:
        """Forget the Twitch login, so the gateway asks for a new one."""
        await self._manager.stop_service("twitch")
        forget_login(self._manager.store.load("twitch", TwitchSettings))
        await self._manager.start_service("twitch")

    # --- the end -------------------------------------------------------------------------

    async def play_test_cue(self) -> None:
        snapshot = self._manager.snapshot()
        system = self._manager.system
        running = any(s.name == "overlay" and s.state == "running" for s in snapshot.services)
        if system is None or not running:
            raise SetupError("The overlay isn't running. Start the system first")
        await system.overlay.play_test_cue()

    async def _save(
        self, key: str, values: Mapping[ConfigPath, JsonValue], *, service: str | None = None
    ) -> None:
        """Save, and restart the system if that changed something or ``service`` isn't running."""
        manager = self._manager
        # In a thread: the save builds a whole system from a copy of the config to check it.
        changed = await asyncio.to_thread(
            manager.editor.save_values, manager.sections[key], values, check=manager.check_config
        )
        if changed:
            names = ", ".join(".".join(str(part) for part in path) for path in changed)
            logger.info("The setup saved %s: %s", key, names)
        services = {s.name: s.state for s in manager.snapshot().services}
        if changed or (service is not None and services.get(service) != "running"):
            await manager.restart_system()
