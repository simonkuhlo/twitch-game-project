"""The manager: hosts the system, rebuilds it from config, and feeds the web UI.

The manager outlives the :class:`System` it runs. Starting the whole system builds a new
one from the configuration files (a new bus, new services), so saved settings take effect
on the next system start or restart. Starting a single service reuses the current build.

It also answers features that edit their own settings and triggers over the bus
(``FeatureSettingsRequested`` / ``SaveFeatureSettings`` / ``SaveFeatureTriggers``), with the
same editor and checks as the settings page, and restarts the system when the admin area asks
for it (``RestartSystem``).
"""

import asyncio
import logging
import os
import threading
from collections import deque
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, field_validator

from tg_contracts import (
    BroadcasterIdentified,
    CancelShow,
    Command,
    ConnectionStateChanged,
    FeatureSettingsReported,
    FeatureSettingsRequested,
    FeatureSettingsSaved,
    FeatureSetupReported,
    LiveCueUpdated,
    Message,
    OperatorPromptCleared,
    OperatorPromptRaised,
    OverlayPagesChanged,
    OverlayUpdated,
    PlayerLoggedIn,
    RestartSystem,
    SaveFeatureSettings,
    SaveFeatureTriggers,
    ScenarioChanged,
    ServiceStateChanged,
    SettingsPath,
    SettingsProblem,
    StageChanged,
    StageShow,
    TriggerSpec,
)
from tg_manager.api import (
    AccountInfo,
    ConnectionInfo,
    FeatureSetupInfo,
    HistoryEntry,
    LogEntry,
    MessageEntry,
    OverlayInfo,
    PromptInfo,
    ScenarioInfo,
    ServiceInfo,
    ShowInfo,
    StageInfo,
    StateSnapshot,
    SystemInfo,
    WebUiInfo,
)
from tg_manager.config_editor import (
    ConfigEditor,
    ConfigPath,
    ConfigSection,
    SaveRejectedError,
    StaleVersionError,
)
from tg_manager.config_transfer import ConfigTransfer
from tg_manager.setup_record import SetupRecord
from tg_manager.system import System, build_system, config_sections
from tg_runtime import (
    ActionConfig,
    ConfigError,
    ConfigStore,
    ContextFilter,
    FeatureDefinition,
    Handler,
    discover_features,
    local_url,
    record_fields,
)
from tg_twitch_gateway import TwitchGateway

logger = logging.getLogger(__name__)

type Update = StateSnapshot | HistoryEntry
"""What the manager sends to open pages (see :mod:`tg_manager.api`)."""


type LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class LogSettings(BaseModel):
    """``[log]`` in ``config/manager.toml``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    level: LogLevel = "INFO"
    """Lowest level shown in the console. ``tgame -v`` shows DEBUG regardless."""
    file: Path | None = Path("data/logs/tgame.jsonl")
    """Log file, one JSON object per line. Relative to the current directory. Remove the
    line (or set it to an empty string) to log only to the console."""
    file_level: LogLevel = "DEBUG"
    """Lowest level written to the file."""
    file_max_mb: float = Field(default=5, gt=0)
    """Size at which the file is rotated (``tgame.jsonl`` becomes ``tgame.jsonl.1``)."""
    file_backups: int = Field(default=3, ge=0)
    """How many rotated files to keep."""

    @field_validator("file", mode="before")
    @classmethod
    def _empty_means_none(cls, value: object) -> object:
        return None if value == "" else value


class SandboxSettings(BaseModel):
    """``[sandbox]`` in ``config/manager.toml``: the second instance of ``tgame sandbox``."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    manager_port: int = Field(default=8191, ge=0, le=65535)
    """Port of the sandbox's manager UI. 0 picks any free port."""
    overlay_port: int = Field(default=8190, ge=0, le=65535)
    """Port of the sandbox's overlay page."""
    web_port: int = Field(default=8192, ge=0, le=65535)
    """Port of the sandbox's player page."""
    admin: str = Field(default="Admin", max_length=25, pattern=r"^\w+$")
    """Name of the admin the sandbox's login box offers."""


class ManagerSettings(BaseModel):
    """``config/manager.toml``. Read once when ``tgame`` starts."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    host: str = "127.0.0.1"
    """Address of the manager UI. Keep 127.0.0.1 unless you know you need LAN access."""
    port: int = Field(default=8091, ge=0, le=65535)
    open_browser: Literal["setup", "always", "never"] = "setup"
    """Open the manager UI in the browser when ``tgame run`` starts. ``setup``: only until
    the guided setup was finished or dismissed."""
    autostart: bool = True
    """Start all services when tgame starts. If false, use Start in the UI."""
    history_size: int = Field(default=500, ge=10, le=100_000)
    """Bus messages and log lines kept for pages that connect later."""
    log: LogSettings = LogSettings()
    sandbox: SandboxSettings = SandboxSettings()


def manager_section() -> ConfigSection:
    return ConfigSection(
        key="manager", title="Manager", model=ManagerSettings, applies="restart of tgame"
    )


class Manager:
    def __init__(
        self,
        config_dir: Path,
        settings: ManagerSettings,
        *,
        environ: Mapping[str, str] | None = None,
        available: Mapping[str, FeatureDefinition[Any]] | None = None,
        sandbox: bool = False,
    ) -> None:
        """``sandbox``: this is ``tgame sandbox``, which never touches OBS or Twitch."""
        self.settings = settings
        self.sandbox = sandbox
        self._config_dir = config_dir
        self._environ = os.environ if environ is None else environ
        self._available = discover_features() if available is None else available
        self.store = ConfigStore(config_dir, environ=self._environ)
        self.editor = ConfigEditor(self.store, self._environ)
        self.transfer = ConfigTransfer(self.editor)
        self.sections: dict[str, ConfigSection] = {
            section.key: section
            for section in [*config_sections(self._available), manager_section()]
        }
        self.system: System | None = None
        self.config_error: str | None = None
        self.config_changed = False
        """Settings were saved after the current system was built."""
        self._setup_record = SetupRecord(self.store)
        self._setup_finished = self._setup_record.is_finished()
        self._scenario: ScenarioInfo | None = None
        self._account: AccountInfo | None = None
        self._overlay_pages: dict[str | None, int] = {}
        self._stages: dict[str, StageChanged] = {}
        self._internet_login: str | None = None
        self._feature_setups: dict[str, FeatureSetupReported] = {}
        self._requested_restart: asyncio.Task[None] | None = None
        self._prompts: dict[str, OperatorPromptRaised] = {}
        self._connections: dict[tuple[str, str], ConnectionStateChanged] = {}
        self._history: deque[HistoryEntry] = deque(maxlen=settings.history_size)
        self._listeners: set[asyncio.Queue[Update]] = set()
        self._observers: list[tuple[type[Message], Handler[Any]]] = []
        self._lock = asyncio.Lock()

    # --- building and running ----------------------------------------------

    def build(self) -> System | None:
        """Read the configuration and create a new system (not started)."""
        self._scenario = None
        self._account = None
        self._overlay_pages.clear()
        self._stages.clear()
        self._internet_login = None
        self._feature_setups.clear()
        self._setup_finished = self._setup_record.is_finished()
        self._prompts.clear()
        self._connections.clear()
        try:
            self.system = build_system(
                self._config_dir, environ=self._environ, available=self._available
            )
        except ConfigError as error:
            self.system = None
            self.config_error = str(error)
            logger.error("Configuration is invalid, nothing started:\n%s", error)
        else:
            self.config_error = None
            self.config_changed = False
            for message_type, handler in self._standard_observers() + self._observers:
                self.system.bus.subscribe(message_type, handler)
        self._publish_state()
        return self.system

    def check_config(self, config_dir: Path) -> None:
        """Raise ConfigError if a system can't be built from ``config_dir``."""
        build_system(config_dir, environ=self._environ, available=self._available)

    async def start_system(self) -> None:
        """Start every service. If none is running, re-read the configuration first."""
        async with self._lock:
            if self.system is None or not self._anything_running(self.system):
                self.build()
            if self.system is not None:
                await self.system.supervisor.start_all()

    async def stop_system(self, reason: str) -> None:
        """Stop every service. ``reason`` is logged first: what asked for it."""
        async with self._lock:
            logger.info("Stopping the system: %s", reason)
            if self.system is not None:
                await self.system.supervisor.stop_all()

    async def restart_system(self, reason: str) -> None:
        """Stop every service, re-read the configuration and start. Logs ``reason`` first."""
        async with self._lock:
            logger.info("Restarting the system: %s", reason)
            if self.system is not None:
                await self.system.supervisor.stop_all()
            system = self.build()
            if system is not None:
                await system.supervisor.start_all()

    async def start_service(self, name: str) -> None:
        async with self._lock:
            await self._require_system().supervisor.start(name)

    async def stop_service(self, name: str) -> None:
        async with self._lock:
            await self._require_system().supervisor.stop(name)

    def observe[M: Message](self, message_type: type[M], handler: Handler[M]) -> None:
        """Subscribe ``handler`` on the current system's bus and on every rebuilt one."""
        self._observers.append((message_type, handler))
        if self.system is not None:
            self.system.bus.subscribe(message_type, handler)

    def config_saved(self) -> None:
        if self.system is not None:
            self.config_changed = True
        self._publish_state()

    def _require_system(self) -> System:
        if self.system is None:
            raise NoSystemError(self.config_error or "The system is not built")
        return self.system

    @staticmethod
    def _anything_running(system: System) -> bool:
        return any(
            system.supervisor.state(name) in ("running", "stopping")
            for name in system.supervisor.names
        )

    # --- what the UI sees ----------------------------------------------------

    def snapshot(self) -> StateSnapshot:
        services: list[ServiceInfo] = []
        web_uis: list[WebUiInfo] = []
        if self.system is not None:
            supervisor = self.system.supervisor
            services = [
                ServiceInfo(
                    name=n,
                    state=supervisor.state(n),
                    error=supervisor.error(n),
                    connections=[
                        ConnectionInfo(
                            target=c.target,
                            state=c.state,
                            detail=c.detail,
                            retry_in_seconds=c.retry_in_seconds,
                            created_at=c.created_at,
                        )
                        for (service, _), c in self._connections.items()
                        if service == n
                    ],
                )
                for n in supervisor.names
            ]
            web_uis = self._web_uis()
        return StateSnapshot(
            system=SystemInfo(
                built=self.system is not None,
                config_error=self.config_error,
                config_changed=self.config_changed,
            ),
            services=services,
            scenario=self._scenario,
            prompts=[
                PromptInfo(key=p.key, service=p.service, text=p.text, url=p.url)
                for p in self._prompts.values()
            ],
            web_uis=web_uis,
            account=self._account,
            overlays=self._overlays(),
            stages=[
                StageInfo(
                    stage=s.stage,
                    running=None if s.running is None else _show_info(s.running),
                    waiting=[_show_info(show) for show in s.waiting],
                )
                for _, s in sorted(self._stages.items())
            ],
            internet_login=self._internet_login,
            feature_setups=[
                FeatureSetupInfo(feature=s.feature, title=s.title, ready=s.ready)
                for s in self._feature_setups.values()
            ],
            setup_finished=self._setup_finished,
        )

    @property
    def setup_finished(self) -> bool:
        return self._setup_finished

    def finish_setup(self) -> None:
        """Remember that the guided setup was finished or dismissed."""
        self._setup_record.finish()
        self._setup_finished = True
        self._publish_state()

    def admin_link(self, feature: str | None = None) -> str:
        """A link that opens the player page's admin area once without a login: the guided setup
        of ``feature``, or the start page. Not a bus message, because those are shown and logged.
        """
        web = self._require_system().game.web
        if web is None:
            raise AdminAreaUnavailableError("The player page is switched off in the settings")
        if web.bound_port is None:
            raise AdminAreaUnavailableError("The player page isn't running. Start the system first")
        if feature is None:
            return web.operator_link()
        if (setup := self._feature_setups.get(feature)) is None:
            raise AdminAreaUnavailableError(f"The feature {feature!r} has no setup")
        return web.operator_link(setup.page)

    def _overlays(self) -> list[OverlayInfo]:
        if self.system is None:
            return []
        service = self.system.overlay
        port = service.bound_port or service.settings.port
        base = local_url(service.settings.host, port)
        general = OverlayInfo(
            key=None,
            title="General overlay",
            url=base,
            pages=self._overlay_pages.get(None, 0),
            stage=None,
        )
        return [
            general,
            *(
                OverlayInfo(
                    key=overlay.key,
                    title=overlay.title,
                    url=f"{base.rstrip('/')}{overlay.path}",
                    pages=self._overlay_pages.get(overlay.key, 0),
                    stage=overlay.config.stage,
                )
                for overlay in service.feature_overlays()
            ),
        ]

    async def cancel_show(self, stage: str, show: str) -> None:
        """End what is on ``stage``, if it is still ``show``."""
        await self._require_system().bus.publish(CancelShow(stage=stage, show=show))

    def _web_uis(self) -> list[WebUiInfo]:
        if self.system is None:
            return []
        overlay = self.system.overlay
        uis = [
            WebUiInfo(
                name="Overlay",
                url=local_url(overlay.settings.host, overlay.bound_port or overlay.settings.port),
            )
        ]
        player = self.system.game.web
        if player is not None:
            uis.append(WebUiInfo(name="Player page", url=player.local_url))
        return uis

    @property
    def history(self) -> list[HistoryEntry]:
        return list(self._history)

    def listen(self) -> asyncio.Queue[Update]:
        """A queue receiving every update from now on. Call :meth:`unlisten` when done."""
        queue: asyncio.Queue[Update] = asyncio.Queue(maxsize=1000)
        self._listeners.add(queue)
        return queue

    def unlisten(self, queue: asyncio.Queue[Update]) -> None:
        self._listeners.discard(queue)

    def emit(self, update: Update) -> None:
        """Send an update to every listener. Messages and log lines (not snapshots) are also
        kept for pages that connect later."""
        if not isinstance(update, StateSnapshot):
            self._history.append(update)
        for queue in self._listeners:
            if not queue.full():  # a page that stopped reading just misses updates
                queue.put_nowait(update)

    def _publish_state(self) -> None:
        self.emit(self.snapshot())

    def _standard_observers(self) -> list[tuple[type[Message], Handler[Any]]]:
        return [
            (Message, self._on_message),
            (ServiceStateChanged, self._on_service_state),
            (ConnectionStateChanged, self._on_connection_state),
            (ScenarioChanged, self._on_scenario),
            (BroadcasterIdentified, self._on_account),
            (OverlayPagesChanged, self._on_overlay_pages),
            (StageChanged, self._on_stage),
            (PlayerLoggedIn, self._on_player_login),
            (OperatorPromptRaised, self._on_prompt_raised),
            (OperatorPromptCleared, self._on_prompt_cleared),
            (FeatureSettingsRequested, self._on_settings_requested),
            (SaveFeatureSettings, self._on_save_settings),
            (SaveFeatureTriggers, self._on_save_triggers),
            (FeatureSetupReported, self._on_feature_setup),
            (RestartSystem, self._on_restart),
        ]

    async def _on_message(self, message: Message) -> None:
        if isinstance(message, (LiveCueUpdated, OverlayUpdated)):
            return  # several per second while one is shown: they would push out all the rest
        self.emit(
            MessageEntry(
                kind="command" if isinstance(message, Command) else "event",
                name=type(message).__name__,
                time=message.created_at,
                data=message.model_dump(mode="json", exclude={"message_id", "created_at"}),
            )
        )

    async def _on_service_state(self, event: ServiceStateChanged) -> None:
        if event.state != "running":  # its connections are gone with it
            for key in [k for k in self._connections if k[0] == event.service]:
                del self._connections[key]
            if event.service == TwitchGateway.name:
                self._account = None
            if self.system is not None and event.service == self.system.overlay.name:
                self._overlay_pages.clear()
            if self.system is not None and event.service == self.system.game.name:
                self._feature_setups.clear()
                self._stages.clear()
        self._publish_state()

    async def _on_connection_state(self, event: ConnectionStateChanged) -> None:
        self._connections[event.service, event.target] = event
        self._publish_state()

    async def _on_scenario(self, event: ScenarioChanged) -> None:
        self._scenario = ScenarioInfo(name=event.scenario, actions=list(event.actions))
        self._publish_state()

    async def _on_account(self, event: BroadcasterIdentified) -> None:
        self._account = AccountInfo(
            name=event.broadcaster.display_name, channel_points=event.channel_points
        )
        self._publish_state()

    async def _on_overlay_pages(self, event: OverlayPagesChanged) -> None:
        self._overlay_pages[event.overlay] = event.count
        self._publish_state()

    async def _on_stage(self, event: StageChanged) -> None:
        if self.system is None or self.system.supervisor.state(self.system.game.name) != "running":
            return  # what is left is announced while the game stops
        self._stages[event.stage] = event
        self._publish_state()

    async def _on_player_login(self, event: PlayerLoggedIn) -> None:
        if event.from_internet:
            self._internet_login = event.viewer.display_name
            self._publish_state()

    async def _on_feature_setup(self, event: FeatureSetupReported) -> None:
        self._feature_setups[event.feature] = event
        self._publish_state()

    async def _on_restart(self, command: RestartSystem) -> None:
        if self._requested_restart is not None:
            return  # one is about to happen, with the same saved configuration
        # Not here: the restart waits until the service that published this has stopped.
        self._requested_restart = asyncio.create_task(
            self._restart_on_request(f"requested by {command.requested_by}")
        )

    async def _restart_on_request(self, reason: str) -> None:
        try:
            await self.restart_system(reason)
        except Exception:
            logger.exception("The requested restart failed")
        finally:
            self._requested_restart = None

    async def _on_prompt_raised(self, event: OperatorPromptRaised) -> None:
        self._prompts[event.key] = event
        self._publish_state()

    async def _on_prompt_cleared(self, event: OperatorPromptCleared) -> None:
        if self._prompts.pop(event.key, None) is not None:
            self._publish_state()

    # --- features editing their own settings and triggers ------------------------------------

    async def _on_settings_requested(self, event: FeatureSettingsRequested) -> None:
        section = self.sections.get(f"features/{event.feature}")
        reply = FeatureSettingsReported(
            request_id=event.message_id, feature=event.feature, settings=None, version=""
        )
        if section is not None:
            view = self.editor.view(section)
            value = view.value if isinstance(view.value, dict) else {}
            settings = value.get("settings")
            reply = reply.model_copy(
                update={
                    "settings": settings if isinstance(settings, dict) else {},
                    "version": view.version,
                    "error": view.error,
                    "locked": tuple(
                        p for o in view.overrides if (p := _inside(SETTINGS, o.path)) is not None
                    ),
                    # Raw values can't be read as triggers for sure, so none while invalid.
                    "triggers": {} if view.error is not None else _triggers(value),
                    "locked_triggers": tuple(
                        name
                        for name in _actions(value)
                        if any(_touches(_triggers_path(name), o.path) for o in view.overrides)
                    ),
                }
            )
        await self._require_system().bus.publish(reply)

    async def _on_save_settings(self, command: SaveFeatureSettings) -> None:
        def edit(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
            return {**value, "settings": command.settings}

        await self._save_for_feature(command, edit, SETTINGS)

    async def _on_save_triggers(self, command: SaveFeatureTriggers) -> None:
        def edit(value: dict[str, JsonValue]) -> dict[str, JsonValue]:
            actions = _actions(value)
            action = actions.get(command.action)
            if not isinstance(action, dict):
                raise SaveRejectedError(
                    f"Feature {command.feature!r} has no action {command.action!r}"
                )
            triggers: list[JsonValue] = [t.model_dump(mode="json") for t in command.triggers]
            return {
                **value,
                "actions": {**actions, command.action: {**action, "triggers": triggers}},
            }

        await self._save_for_feature(command, edit, _triggers_path(command.action))

    async def _save_for_feature(
        self,
        command: SaveFeatureSettings | SaveFeatureTriggers,
        edit: Callable[[dict[str, JsonValue]], dict[str, JsonValue]],
        part: ConfigPath,
    ) -> None:
        """Save what ``edit`` makes of the feature's whole config, and answer. ``part`` is
        what the feature edits; problems in it are reported relative to it."""
        bus = self._require_system().bus
        key = f"features/{command.feature}"

        def answer(
            outcome: Literal["saved", "unchanged", "invalid", "stale"],
            message: str = "",
            *,
            problems: tuple[SettingsProblem, ...] = (),
            version: str | None = None,
        ) -> FeatureSettingsSaved:
            return FeatureSettingsSaved(
                request_id=command.message_id,
                feature=command.feature,
                outcome=outcome,
                message=message,
                problems=problems,
                version=version,
            )

        section = self.sections.get(key)
        if section is None:
            await bus.publish(answer("invalid", f"There is no feature {command.feature!r}"))
            return
        view = self.editor.view(section)
        try:
            edited = edit(view.value if isinstance(view.value, dict) else {})
            # In a thread: the save builds a whole system from a copy of the config to check it.
            changed = await asyncio.to_thread(
                self.editor.save,
                section,
                edited,
                version=command.version,
                check=self.check_config,
            )
        except StaleVersionError as error:
            await bus.publish(answer("stale", f"{error}. Load the settings again."))
            return
        except SaveRejectedError as error:
            problems = tuple(
                SettingsProblem(
                    path=path if (inside := _inside(part, path)) is None else inside, message=text
                )
                for path, text in error.errors
            )
            await bus.publish(answer("invalid", str(error), problems=problems))
            return
        version = self.editor.view(section).version
        if changed:
            logger.info("Feature %s saved its configuration to %s", command.feature, key)
            self.config_saved()
        await bus.publish(answer("saved" if changed else "unchanged", version=version))


SETTINGS: ConfigPath = ("settings",)
"""Where a feature's own settings are in its config."""


def _triggers_path(action: str) -> ConfigPath:
    return ("actions", action, "triggers")


def _inside(part: ConfigPath, path: ConfigPath) -> SettingsPath | None:
    """``path`` relative to ``part`` of a feature's config; ``None`` if it is elsewhere."""
    return path[len(part) :] if path[: len(part)] == part else None


def _touches(a: ConfigPath, b: ConfigPath) -> bool:
    """One path is inside the other, or they are equal."""
    return all(x == y for x, y in zip(a, b, strict=False))


def _actions(value: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    actions = value.get("actions")
    return actions if isinstance(actions, dict) else {}


def _triggers(value: Mapping[str, JsonValue]) -> dict[str, tuple[TriggerSpec, ...]]:
    """The triggers of each action in a feature's valid config."""
    return {
        name: ActionConfig.model_validate(action).triggers
        for name, action in _actions(value).items()
    }


class AdminAreaUnavailableError(RuntimeError):
    """The player page can't be opened. The message is meant for the streamer."""


class NoSystemError(RuntimeError):
    """There is no built system, usually because the configuration is invalid."""


class UiLogHandler(logging.Handler):
    """Forwards log records to the manager UI. Safe to call from any thread."""

    def __init__(self, manager: Manager, loop: asyncio.AbstractEventLoop) -> None:
        super().__init__(logging.INFO)
        self.addFilter(ContextFilter())
        self._manager = manager
        self._loop = loop
        self._loop_thread = threading.get_ident()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = record.getMessage()
            if record.exc_info and record.exc_info[1] is not None:
                error = record.exc_info[1]
                text += f"\n{type(error).__name__}: {error}"
            update = LogEntry(
                time=record.created,
                level=record.levelname,
                logger=record.name,
                text=text,
                fields=record_fields(record),
            )
            if threading.get_ident() == self._loop_thread:
                self._manager.emit(update)
            else:
                self._loop.call_soon_threadsafe(self._manager.emit, update)
        except Exception:  # logging must never raise; the loop may be closed at exit
            self.handleError(record)


def _show_info(show: StageShow) -> ShowInfo:
    return ShowInfo(show=show.show, title=show.title, overlay=show.overlay, since=show.since)
