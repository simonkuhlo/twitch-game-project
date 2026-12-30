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
from ipaddress import ip_address
from urllib.parse import urlsplit

from pydantic import JsonValue, SecretStr

from tg_game import ScenariosSettings, WebSettings
from tg_manager import internet
from tg_manager.api import (
    InternetCheck,
    InternetSetup,
    ObsSetup,
    ObsSetupRequest,
    SetupDetails,
    TwitchSetup,
)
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
from tg_twitch_gateway import TwitchSettings, forget_login

logger = logging.getLogger(__name__)

LOGIN_CALLBACK = "/login/callback"
START_TIMEOUT_S = 10
"""How long a check waits for the player page after a restart."""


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
        # Twitch redirects to localhost or to HTTPS addresses only.
        on_internet = web.public_url if web.internet_host is not None else None
        if on_internet is not None:
            addresses.append(on_internet)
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
                redirect_urls=[f"{address}{LOGIN_CALLBACK}" for address in addresses],
            ),
            internet=InternetSetup(
                address=on_internet,
                port=web.port,
                dev_login=web.dev_login,
                admin_from_internet=web.admin_from_internet,
            ),
        )

    def _refuse_in_sandbox(self) -> None:
        # Its settings are fixed anyway, but some steps talk to OBS before they save.
        if self._manager.sandbox:
            raise SetupError("This is a sandbox: OBS, Twitch and the internet stay off")

    # --- OBS -----------------------------------------------------------------------------

    async def connect_obs(self, request: ObsSetupRequest) -> ObsScenes:
        """Try the connection; save it only if it works."""
        self._refuse_in_sandbox()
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
        self._refuse_in_sandbox()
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

    async def add_overlay(self, scene: str, key: str | None = None) -> OverlayOutcome:
        """``key``: a feature overlay; ``None``: the general one."""
        self._refuse_in_sandbox()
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
        path, title = "/", None
        if key is not None:
            found = {o.key: o for o in overlay.feature_overlays()}.get(key)
            if found is None:
                raise SetupError(f"There is no overlay {key!r}")
            path, title = found.path, found.title
        url = f"http://127.0.0.1:{port}{path}"
        outcome = await add_overlay(obs, scene=scene, url=url, title=title)
        logger.info("%s in OBS scene %r: %s", title or "Overlay", scene, outcome)
        return outcome

    # --- Twitch --------------------------------------------------------------------------

    async def connect_twitch(self, client_id: str | None) -> None:
        """Switch Twitch on, with another application if ``client_id`` is given."""
        self._refuse_in_sandbox()
        values: dict[ConfigPath, JsonValue] = {("enabled",): True}
        if client_id is not None:
            values[("client_id",)] = client_id
        elif not self._manager.store.load("twitch", TwitchSettings).client_id:
            raise SetupError("Enter the client ID of your Twitch application")
        await self._save("twitch", values, service="twitch")

    async def change_account(self) -> None:
        """Forget the Twitch login, so the gateway asks for a new one."""
        self._refuse_in_sandbox()
        await self._manager.stop_service("twitch")
        forget_login(self._manager.store.load("twitch", TwitchSettings))
        await self._manager.start_service("twitch")

    # --- the player page on the internet ---------------------------------------------------

    async def go_online(self, address: str) -> None:
        """Save the address viewers use, and the login that works best there."""
        self._refuse_in_sandbox()
        values: dict[ConfigPath, JsonValue] = {
            ("enabled",): True,
            ("public_url",): _internet_address(address),
            ("login",): "redirect",
        }
        await self._save("web", values, service="game")

    async def go_offline(self) -> None:
        """Forget the address. The tunnel itself can only be stopped by the streamer."""
        values: dict[ConfigPath, JsonValue] = {("public_url",): None, ("login",): "device_code"}
        await self._save("web", values)
        if self._manager.store.load("web", WebSettings).public_url is not None:
            await self._save("web", values)  # the local file hid one in the config file

    async def check_internet(self) -> InternetCheck:
        settings = self._manager.store.load("web", WebSettings)
        if settings.public_url is None or settings.internet_host is None:
            raise SetupError("Enter the address of the player page first")
        system = self._manager.system
        if system is None:
            raise NoSystemError("The system isn't running")
        web = system.game.web
        if web is None:
            raise SetupError("The player page is switched off")
        try:
            async with asyncio.timeout(START_TIMEOUT_S):
                while web.bound_port is None:  # noqa: ASYNC110 - it starts within a moment
                    await asyncio.sleep(0.05)
        except TimeoutError:
            raise SetupError("The player page isn't running. Start the system first") from None
        async with internet.new_client() as http:
            return await internet.check_address(http, settings.public_url, web.run_id)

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
            await manager.restart_system(
                f"the setup saved {key}" if changed else f"the setup needs the {service} service"
            )


def _internet_address(text: str) -> str:
    """What the streamer typed as an HTTPS address; the settings check the rest."""
    text = text.strip()
    address = text if "://" in text else f"https://{text}"
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        host, parts = "", urlsplit("")
    if parts.scheme != "https":
        raise SetupError("The address must start with https://, or viewers can't log in")
    if "." not in host or host.endswith(".localhost") or _is_ip(host) or " " in host:
        raise SetupError("Enter the whole address, like game.example.com")
    return address


def _is_ip(host: str) -> bool:
    try:
        ip_address(host)
    except ValueError:
        return False
    return True
