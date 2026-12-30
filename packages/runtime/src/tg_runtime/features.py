"""The feature API: how a feature package plugs into the system.

A feature package exposes one :class:`FeatureDefinition` and announces it through the
``tgame.features`` entry point group in its ``pyproject.toml``::

    [project.entry-points."tgame.features"]
    cards = "tg_feature_cards:feature"

Every feature has one config file, ``config/features/<key>.toml``, layered on top of the
``defaults.toml`` shipped in the feature package. Its structure is the same for all features::

    [settings]            # feature-specific, validated by the feature's settings model
    [actions.<name>]      # which triggers start the action (generic, see ActionConfig)
    [cues.<name>]         # overlay template and timing (generic, see CueConfig)
    [live_cues.<name>]    # overlay script (generic, see LiveCueConfig)
    [overlays.<name>]     # an overlay page of the feature's own (generic, see OverlayConfig)
"""

import asyncio
import logging
import sqlite3
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping, Sequence, Set
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, cast

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, JsonValue, create_model

from tg_contracts import (
    ActionTriggered,
    CueClock,
    FeatureSettingsReported,
    FeatureSettingsRequested,
    FeatureSettingsSaved,
    FeatureSetupReported,
    Message,
    PlayCue,
    SaveFeatureSettings,
    SaveFeatureTriggers,
    TriggerSpec,
)
from tg_runtime.bus import EventBus, Handler, Subscription, request
from tg_runtime.live_cues import LiveCue
from tg_runtime.overlays import Overlay
from tg_runtime.settings import ConfigError, ConfigStore, read_toml, validate
from tg_runtime.stages import DEFAULT_STAGE, ShowCancelledError, StageBusyError, Stages
from tg_runtime.storage import FeatureStorage
from tg_runtime.web import (
    SETUP_TITLE_PREFIX,
    AdminContribution,
    AdminModule,
    PlayerFinder,
    SetupContribution,
    WebContribution,
)

logger = logging.getLogger(__name__)

ENTRY_POINT_GROUP = "tgame.features"

type ActionHandler = Callable[[ActionTriggered], Awaitable[None]]


# --- Generic per-feature configuration -----------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)


class ActionConfig(_Strict):
    enabled: bool = True
    triggers: tuple[TriggerSpec, ...] = ()


class CueConfig(_Strict):
    template: str
    """Path of the HTML template, relative to the feature's ``assets/`` folder."""
    duration_ms: int = Field(default=4000, ge=0)


class LiveCueConfig(_Strict):
    script: str = Field(pattern=r"\.m?js$")
    """Path of the JavaScript module that draws it, relative to the feature's ``assets/``."""
    buffer_ms: int = Field(default=500, ge=0)
    """How far the overlay stays behind, so everything arrives before it has to be shown."""


class OverlayConfig(_Strict):
    script: str = Field(pattern=r"\.m?js$")
    """Path of the JavaScript module that draws it, relative to the feature's ``assets/``."""
    title: str | None = Field(default=None, min_length=1)
    """What the manager and OBS call it. Omitted: ``<feature>: <overlay>``."""
    stage: str = Field(default=DEFAULT_STAGE, pattern=r"^[a-z0-9_-]+$")
    """Overlays on the same stage take turns with everything big they show. Give an overlay a
    stage of its own if it may show something at the same time as the others."""
    buffer_ms: int = Field(default=500, ge=0)
    """How far the page stays behind, so everything arrives before it has to be shown."""


class FeatureConfig(_Strict):
    settings: dict[str, Any] = {}
    actions: dict[str, ActionConfig] = {}
    cues: dict[str, CueConfig] = {}
    live_cues: dict[str, LiveCueConfig] = {}
    overlays: dict[str, OverlayConfig] = {}


# --- Definition and loaded state -----------------------------------------


@dataclass(frozen=True, kw_only=True)
class FeatureDemo[S: BaseModel]:
    """Demo data for a sandbox (``tgame sandbox``). Never used by the real game."""

    config: Path
    """The feature's config file in the sandbox, like ``config/features/<key>.toml``."""
    files: Path | None = None
    """A folder that becomes :attr:`LoadedFeature.files_dir`."""
    fill: Callable[[FeatureContext[S]], Awaitable[None]] | None = None
    """Adds e.g. players to the feature's storage. Called once before the sandbox starts, with
    :attr:`config` and :attr:`files` in place; the context has a data folder but no running
    system around it. Viewers with the id ``dev-<name>`` can be tried with a dev login."""


@dataclass(frozen=True, kw_only=True)
class FeatureDefinition[S: BaseModel]:
    """What a feature package exports. Pure description, no side effects."""

    key: str
    """Short unique name, also the prefix of all its action and cue keys."""
    root: Path
    """The feature package directory; ``defaults.toml`` and ``assets/`` live here."""
    settings_model: type[S]
    setup: Callable[[FeatureContext[S]], None]
    """Called once when the game host starts: register action handlers here."""
    validate: Callable[[LoadedFeature[S]], None] | None = None
    """Checks what the settings model can't see, e.g. the ``args`` of triggers. Called whenever
    the configuration is loaded, so ``tgame check`` and saving in the manager refuse it too.
    Raise :class:`~tg_runtime.settings.ConfigError` naming the key; change nothing."""
    served_folders: tuple[str, ...] = ()
    """Folders in :attr:`LoadedFeature.files_dir` whose files are served like assets, e.g.
    ``("pictures",)``: the asset path ``pictures/a.png`` is ``<files_dir>/pictures/a.png``.
    Everybody who can open the pages can read these files."""
    demo: FeatureDemo[S] | None = None
    """What ``tgame sandbox`` starts with. Without it, the feature starts empty there."""

    @property
    def defaults_path(self) -> Path:
        return self.root / "defaults.toml"

    def config_model(self) -> type[BaseModel]:
        """:class:`FeatureConfig` with ``settings`` typed as this feature's settings model.

        Describes the whole ``config/features/<key>.toml`` in one model, e.g. for a
        JSON schema. Loading still goes through :meth:`load`.
        """
        return create_model(
            f"{self.key.title()}FeatureConfig",
            __base__=FeatureConfig,
            settings=(self.settings_model, ...),
        )

    def load(self, store: ConfigStore, *, data_dir: Path | None = None) -> LoadedFeature[S]:
        """Merge defaults and config, then validate the generic part and the settings.

        ``data_dir`` is where features keep their data (see :attr:`LoadedFeature.files_dir`)."""
        section = f"features/{self.key}"
        source = store.describe(section)
        defaults = read_toml(self.defaults_path)
        raw = store.raw(section, defaults=defaults)
        config = validate(FeatureConfig, raw, source=source)
        settings = validate(self.settings_model, config.settings, source=f"[settings] of {source}")
        if unknown := config.actions.keys() - defaults.get("actions", {}).keys():
            raise ConfigError(
                f"Invalid configuration in {source}: feature {self.key!r} has no action "
                f"{', '.join(f'actions.{name}' for name in sorted(unknown))}"
            )
        loaded = LoadedFeature(
            definition=self,
            settings=settings,
            config=config,
            files_dir=None if data_dir is None else data_dir / self.key,
        )
        if self.validate is not None:
            self.validate(loaded)
        return loaded


@dataclass(frozen=True, kw_only=True)
class LoadedFeature[S: BaseModel]:
    definition: FeatureDefinition[S]
    settings: S
    config: FeatureConfig
    files_dir: Path | None = None
    """``<data_dir>/<key>/``: for files the feature reads and writes itself. It may not exist
    yet. ``None`` when loaded without a data folder."""

    @property
    def key(self) -> str:
        return self.definition.key

    @property
    def assets_dir(self) -> Path:
        return self.definition.root / "assets"

    @property
    def served_folders(self) -> dict[str, Path]:
        """Folder name → folder, for the :class:`~tg_runtime.assets.AssetResolver`."""
        if self.files_dir is None:
            return {}
        return {name: self.files_dir / name for name in self.definition.served_folders}

    def triggers(self, name: str) -> tuple[TriggerSpec, ...]:
        """The configured triggers of action ``name``, e.g. to check their ``args`` in
        :attr:`FeatureDefinition.validate`."""
        action = self.config.actions.get(name)
        if action is None:
            raise ConfigError(f"Feature {self.key!r} has no action {name!r} configured")
        return action.triggers

    def qualify(self, name: str) -> str:
        """``open_pack`` → ``cards.open_pack``."""
        return f"{self.key}.{name}"

    @property
    def overlays(self) -> dict[str, OverlayConfig]:
        """The feature's overlays by fully qualified key."""
        return {self.qualify(name): overlay for name, overlay in self.config.overlays.items()}

    @property
    def enabled_actions(self) -> dict[str, ActionConfig]:
        """Enabled actions by fully qualified key, in config order."""
        return {
            self.qualify(name): action
            for name, action in self.config.actions.items()
            if action.enabled
        }


# --- What a feature sees -------------------------------------------------


class FeatureContext[S: BaseModel]:
    """Passed to ``FeatureDefinition.setup``. Everything a feature may use."""

    def __init__(
        self,
        feature: LoadedFeature[S],
        bus: EventBus,
        *,
        data_dir: Path | None = None,
        page_url: Callable[[], str | None] | None = None,
        on_switched: Callable[[], None] | None = None,
        stages: Stages | None = None,
    ) -> None:
        """``stages``: shared by all features of a game. Omitted, the feature has its own."""
        self._feature = feature
        self._bus = bus
        self._data_dir = data_dir
        self._page_url = page_url
        self._on_switched = on_switched
        self._handlers: dict[str, ActionHandler] = {}
        self._switched_off: set[str] = set()
        self._subscriptions: list[Subscription] = []
        self._tasks: set[asyncio.Task[None]] = set()
        self._live_cues: set[LiveCue] = set()
        self._overlays: dict[str, Overlay] = {}
        self._stages = stages or Stages(bus, stages_of([feature]))
        self._on_start: list[Callable[[], Awaitable[None]]] = []
        self._storage: FeatureStorage | None = None
        self._web: WebContribution | None = None
        self._admin: AdminContribution | None = None
        self._guided_setup: SetupContribution | None = None

    @property
    def key(self) -> str:
        return self._feature.key

    @property
    def feature(self) -> LoadedFeature[S]:
        """The loaded feature: its whole config and its files folder."""
        return self._feature

    @property
    def settings(self) -> S:
        return self._feature.settings

    def page_url(self) -> str | None:
        """URL of this feature's player page, or ``None`` when the player page is not served.

        Built from the address viewers use (``public_url`` in ``config/web.toml``, else the web
        server's own address), so it follows changes there. Features that post a
        link to their page should use this instead of a hardcoded URL.
        """
        return None if self._page_url is None else self._page_url()

    @property
    def web_contribution(self) -> WebContribution | None:
        """What this feature registered with :meth:`web`, for the web server."""
        return self._web

    @property
    def admin_contribution(self) -> AdminContribution | None:
        """What this feature registered with :meth:`admin`, for the web server."""
        return self._admin

    @property
    def setup_contribution(self) -> SetupContribution | None:
        """What this feature registered with :meth:`guided_setup`, for the game host."""
        return self._guided_setup

    @property
    def handlers(self) -> Mapping[str, ActionHandler]:
        """Registered handlers by fully qualified action key."""
        return self._handlers

    def action(self, name: str, handler: ActionHandler) -> None:
        """Register the handler for action ``name``. Its triggers come from config."""
        if name not in self._feature.config.actions:
            raise ConfigError(
                f"Feature {self.key!r} registers action {name!r}, but it has no "
                f"[actions.{name}] entry in its defaults.toml or config"
            )
        self._handlers[self._feature.qualify(name)] = handler

    def switch_action(self, name: str, *, on: bool) -> None:
        """Make action ``name`` available or not, e.g. one that only makes sense while something
        is running. All actions are on until switched off, again after every start.

        An action is available if it is switched on *and* the active scenario offers it. The
        switch applies at once: from now on the handler isn't called while it is off, and
        redemptions are refunded. Rewards and chat commands follow in the background, so this
        doesn't wait for Twitch. Call it in ``setup`` or at any time later.
        """
        if name not in self._feature.config.actions:
            raise ConfigError(f"Feature {self.key!r} has no action {name!r} to switch")
        key = self._feature.qualify(name)
        if on == (key not in self._switched_off):
            return
        if on:
            self._switched_off.remove(key)
        else:
            self._switched_off.add(key)
        logger.info("%s is switched %s", key, "on" if on else "off")
        if self._on_switched is not None:
            self._on_switched()

    @property
    def switched_off(self) -> Set[str]:
        """Fully qualified keys of the actions that are switched off, for the game host."""
        return self._switched_off

    def open_storage(
        self,
        migrations: Sequence[str],
        *,
        prepare: Callable[[sqlite3.Connection], None] | None = None,
    ) -> FeatureStorage:
        """This feature's own SQLite database, created and migrated on first use.

        Call once in ``setup``. ``migrations`` are SQL scripts applied in order; see
        :mod:`tg_runtime.storage`. ``prepare`` runs each time the database is opened, after
        the migrations. The host closes the database when it stops.
        """
        if self._storage is not None:
            raise RuntimeError(f"Feature {self.key!r} opened its storage twice")
        if self._data_dir is None:
            raise RuntimeError("This context has no data directory, so no storage")
        self._storage = FeatureStorage(
            self._data_dir / f"{self.key}.sqlite3", migrations, prepare=prepare
        )
        return self._storage

    def web(self, *, title: str, router: APIRouter | None = None, pages: str | None = None) -> None:
        """Contribute to the player web page (see :mod:`tg_runtime.web`).

        ``router`` is served under ``/f/<feature>/api/``; ``pages`` is a folder in the
        feature package (like ``"pages"``), served under ``/f/<feature>/``, together with
        the feature's assets under ``/f/<feature>/assets/``. Call once in ``setup``.
        """
        if self._web is not None:
            raise RuntimeError(f"Feature {self.key!r} registered its web part twice")
        pages_dir = assets_dir = None
        if pages is not None:
            if self._feature.assets_dir.is_dir():
                assets_dir = self._feature.assets_dir
            pages_dir = self._feature.definition.root / pages
            if not (pages_dir / "index.html").is_file():
                raise ConfigError(f"Feature {self.key!r}: no index.html in {pages_dir}")
        self._web = WebContribution(
            feature=self.key,
            title=title,
            router=router,
            pages_dir=pages_dir,
            assets_dir=assets_dir,
            served_folders=self._feature.served_folders if pages is not None else {},
        )

    def admin(
        self,
        *,
        title: str,
        router: APIRouter | None = None,
        tabs: Mapping[str, str] | None = None,
        find_players: PlayerFinder | None = None,
        columns: Mapping[str, str] | None = None,
        pages: Mapping[str, str] | None = None,
        tools: Mapping[str, str] | None = None,
    ) -> None:
        """Contribute to the player page's admin area (see :mod:`tg_runtime.web`).

        ``router`` is served under ``/f/<feature>/api/admin/``, to admins only.

        ``tabs``, ``pages`` and ``tools`` map titles to modules in the folder given to
        :meth:`web` as ``pages`` (like ``{"Balancing": "admin/balance.js"}``). The file's name
        without its ending becomes part of the address. ``tabs`` export ``PlayerTab`` and are
        shown for each player the admin opens; ``pages`` (an entry in the menu each) and
        ``tools`` (listed under *Tools*) export ``AdminPage``.

        ``find_players`` lets the player list find this feature's players; ``columns`` (key →
        title) are the values it reports about them. ``title`` names the feature where several
        features meet. Call once in ``setup``, after :meth:`web` if there is any module.
        """
        if self._admin is not None:
            raise RuntimeError(f"Feature {self.key!r} registered its admin part twice")

        def modules(titles: Mapping[str, str] | None) -> tuple[AdminModule, ...]:
            return tuple(
                AdminModule(key=Path(module).stem, title=title, module=self._module_url(module))
                for title, module in (titles or {}).items()
            )

        admin_tabs, admin_pages, admin_tools = modules(tabs), modules(pages), modules(tools)
        for group in (admin_tabs, (*admin_pages, *admin_tools)):  # each shares its addresses
            if len({module.key for module in group}) < len(group):
                raise RuntimeError(f"Feature {self.key!r}: two admin modules have the same name")
        if columns and find_players is None:
            raise RuntimeError(f"Feature {self.key!r}: admin columns need find_players")
        self._admin = AdminContribution(
            feature=self.key,
            title=title,
            router=router,
            tabs=admin_tabs,
            find_players=find_players,
            columns=dict(columns or {}),
            pages=admin_pages,
            tools=admin_tools,
        )

    def _module_url(self, module: str) -> str:
        """The address of an ES module in the folder given to :meth:`web`."""
        pages_dir = self._web.pages_dir if self._web is not None else None
        if pages_dir is None:
            raise RuntimeError(
                f"Feature {self.key!r}: pages of the admin area need ctx.web(pages=...)"
            )
        if not (pages_dir / module).is_file():
            raise ConfigError(f"Feature {self.key!r}: no admin module {module} in {pages_dir}")
        return f"/f/{self.key}/{module}"

    def guided_setup(self, *, title: str, module: str, ready: bool) -> None:
        """Contribute a page that leads the streamer through setting this feature up.

        The manager lists the setups of all features with their state and opens them; the
        page is part of the admin area, at ``/admin/setup/<feature>``. ``module``, in the folder
        given to :meth:`web` as ``pages``, exports ``SetupPage``. ``ready`` says whether the
        feature can be used now; if that changes without a restart, call :meth:`report_setup`.
        Call once in ``setup``, after :meth:`web`.

        ``title`` is the name of what is being set up, e.g. "Demo game". It is shown as
        "Setup: Demo game", so the setups of all features are named alike.
        """
        if self._guided_setup is not None:
            raise RuntimeError(f"Feature {self.key!r} registered its guided setup twice")
        self._guided_setup = SetupContribution(
            feature=self.key,
            title=f"{SETUP_TITLE_PREFIX}{title}",
            module=self._module_url(module),
            ready=ready,
        )

    async def report_setup(self, *, ready: bool) -> None:
        """Tell the manager whether the feature can be used now (see :meth:`guided_setup`).
        The host does this once by itself when everything has started."""
        setup = self._guided_setup
        if setup is None:
            raise RuntimeError(f"Feature {self.key!r} has no guided setup to report on")
        setup.ready = ready
        await self._bus.publish(
            FeatureSetupReported(
                feature=self.key, title=setup.title, page=setup.page, ready=setup.ready
            )
        )

    async def read_settings(self) -> FeatureSettingsReported:
        """This feature's settings and the triggers of its actions as saved in its config file
        (with the defaults and every other layer), to edit them; not necessarily what runs now
        (see :meth:`save_settings` and :meth:`save_triggers`).

        Raises :class:`~tg_runtime.bus.NoReplyError` if nobody owns the configuration (the
        manager answers; there is none in some tests and tools).
        """
        return await request(
            self._bus,
            FeatureSettingsRequested(feature=self.key),
            FeatureSettingsReported,
            reply_within=2,  # the manager answers while handling the request
        )

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved:
        """Write this feature's whole ``settings`` table (as :meth:`read_settings` gave it,
        changed) to its config file. The manager checks it like its own settings form does
        and keeps comments and untouched values. It takes effect when the system is restarted
        (the manager shows that). Raises :class:`~tg_runtime.bus.NoReplyError` like
        :meth:`read_settings`.
        """
        command = SaveFeatureSettings(feature=self.key, settings=dict(settings), version=version)
        return await request(self._bus, command, FeatureSettingsSaved, reply_within=2)

    async def save_triggers(
        self, action: str, triggers: Sequence[TriggerSpec], *, version: str
    ) -> FeatureSettingsSaved:
        """Write all triggers of this feature's action ``action`` (as :meth:`read_settings`
        gave them, changed) to its config file, like :meth:`save_settings` does with the
        settings."""
        command = SaveFeatureTriggers(
            feature=self.key, action=action, triggers=tuple(triggers), version=version
        )
        return await request(self._bus, command, FeatureSettingsSaved, reply_within=2)

    async def play_cue(
        self, name: str, /, *, duration_ms: int | None = None, **data: JsonValue
    ) -> None:
        """Ask the overlay to play one of this feature's cues.

        ``duration_ms`` overrides the configured duration, for cues whose length depends on
        their data (e.g. the number of cards shown).
        """
        if name not in self._feature.config.cues:
            raise ConfigError(f"Feature {self.key!r} has no cue {name!r} configured")
        await self._bus.publish(
            PlayCue(cue=self._feature.qualify(name), data=data, duration_ms=duration_ms)
        )

    async def start_live_cue(
        self, name: str, /, *, clock: CueClock | None = None, **state: JsonValue
    ) -> LiveCue:
        """Show one of this feature's live cues in the overlay, until its ``end`` is called or
        the host stops. ``state`` is everything needed to draw it now; change it with
        :meth:`LiveCue.update <tg_runtime.live_cues.LiveCue.update>`.

        ``clock``: for a cue that goes along with time (see
        :class:`~tg_runtime.live_cues.Stopwatch`).
        """
        if name not in self._feature.config.live_cues:
            raise ConfigError(f"Feature {self.key!r} has no live cue {name!r} configured")
        cue = LiveCue(self._bus, self._feature.qualify(name), on_end=self._live_cues.discard)
        self._live_cues.add(cue)
        await cue.start(state, clock=clock)
        return cue

    def overlay(self, name: str) -> Overlay:
        """The feature's overlay page ``[overlays.<name>]``, to show something on it and change
        it. Always the same object; it is cleared when the host stops. May be used in ``setup``.
        """
        self._require_overlay(name)
        if name not in self._overlays:
            self._overlays[name] = Overlay(self._bus, self._feature.qualify(name))
        return self._overlays[name]

    def stage(
        self, overlay: str, title: str, *, max_wait: float | None = None
    ) -> AbstractAsyncContextManager[None]:
        """Book the stage of the feature's ``overlay`` for something big: ``async with`` waits
        for the turn and keeps the stage until the block ends. ``title`` tells the streamer what
        it is.

        Raises :class:`~tg_runtime.stages.StageBusyError` if it takes longer than ``max_wait``
        seconds, and :class:`~tg_runtime.stages.ShowCancelledError` if the streamer ended the
        show. An action handler may let both through: the redemption is refunded then.
        """
        self._require_overlay(overlay)
        return self._stages.book(self._feature.qualify(overlay), title, max_wait=max_wait)

    def stage_is_busy(self, overlay: str) -> bool:
        """Whether :meth:`stage` would have to wait now."""
        self._require_overlay(overlay)
        return self._stages.is_busy(self._feature.qualify(overlay))

    def _require_overlay(self, name: str) -> None:
        if name not in self._feature.config.overlays:
            raise ConfigError(f"Feature {self.key!r} has no overlay {name!r} configured")

    async def publish(self, message: Message) -> None:
        await self._bus.publish(message)

    def subscribe[M: Message](self, message_type: type[M], handler: Handler[M]) -> None:
        """Like ``EventBus.subscribe``, but cancelled automatically when the host stops."""
        self._subscriptions.append(self._bus.subscribe(message_type, handler))

    def on_start(self, prepare: Callable[[], Awaitable[None]]) -> None:
        """Have the host await ``prepare`` once, after the setup of all features and before
        anything reaches them: for what ``setup`` can't do because it isn't ``async``, e.g.
        reading the storage. If it fails, the game doesn't start. Call it in ``setup``.
        """
        self._on_start.append(prepare)

    async def start(self) -> None:
        """Called by the host once all features are set up. Features don't call this."""
        for prepare in self._on_start:
            await prepare()

    def spawn(self, coroutine: Coroutine[Any, Any, None], *, name: str) -> asyncio.Task[None]:
        """Run ``coroutine`` in the background, e.g. a loop that works through a queue.

        For work that must outlive the action handler that starts it (handlers should
        return quickly). Call it from a handler, not in ``setup``. The host cancels the task
        when it stops; an exception in it is logged.
        """
        task = asyncio.create_task(coroutine, name=f"{self.key}.{name}")
        self._tasks.add(task)
        task.add_done_callback(self._task_done)
        return task

    def _task_done(self, task: asyncio.Task[None]) -> None:
        self._tasks.discard(task)
        if task.cancelled():
            return
        error = task.exception()
        if isinstance(error, (ShowCancelledError, StageBusyError)):
            logger.info("Background task %s ended: %s", task.get_name(), error)
        elif error is not None:
            logger.error("Background task %s failed", task.get_name(), exc_info=error)

    async def close(self) -> None:
        """Called by the host on shutdown. Features don't call this."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        for cue in list(self._live_cues):
            await cue.end()
        for overlay in self._overlays.values():
            await overlay.close()
        for subscription in self._subscriptions:
            subscription.cancel()
        self._subscriptions.clear()
        if self._storage is not None:
            await self._storage.close()
            self._storage = None


def stages_of(features: Iterable[LoadedFeature[Any]]) -> dict[str, str]:
    """The stage of every overlay, for :class:`~tg_runtime.stages.Stages`."""
    return {key: overlay.stage for f in features for key, overlay in f.overlays.items()}


# --- Discovery -----------------------------------------------------------


def discover_features() -> dict[str, FeatureDefinition[Any]]:
    """All feature definitions installed in the environment, by key."""
    found: dict[str, FeatureDefinition[Any]] = {}
    for entry_point in entry_points(group=ENTRY_POINT_GROUP):
        definition: object = entry_point.load()
        if not isinstance(definition, FeatureDefinition):
            raise TypeError(f"Entry point {entry_point.value} is not a FeatureDefinition")
        # The settings type of a discovered feature is only known to the feature itself.
        feature = cast(FeatureDefinition[Any], definition)
        if feature.key != entry_point.name:
            raise ValueError(
                f"Entry point name {entry_point.name!r} differs from feature key {feature.key!r}"
            )
        found[feature.key] = feature
    return found


def load_features(
    store: ConfigStore,
    enabled: Iterable[str],
    available: Mapping[str, FeatureDefinition[Any]],
    *,
    data_dir: Path | None = None,
) -> list[LoadedFeature[Any]]:
    """Load and validate the enabled features, in the order given."""
    loaded: list[LoadedFeature[Any]] = []
    for key in enabled:
        definition = available.get(key)
        if definition is None:
            raise ConfigError(
                f"Feature {key!r} is enabled but not installed. "
                f"Installed features: {', '.join(sorted(available)) or 'none'}"
            )
        loaded.append(definition.load(store, data_dir=data_dir))
        logger.info("Loaded feature %s", key)
    return loaded
