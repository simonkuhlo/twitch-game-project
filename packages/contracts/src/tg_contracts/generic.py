"""Feature-agnostic messages: the vocabulary infrastructure and features share.

None of these name a specific feature. Features are identified only by keys,
e.g. the action key ``cards.open_pack`` or the cue key ``cards.pack_opened``.
"""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tg_contracts.messages import Command, Event
from tg_contracts.triggers import TriggerKind, TriggerSpec


class Viewer(BaseModel):
    """A chat user. ``id`` is the stable platform id; names can change."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    login: str
    display_name: str


# --- Actions -------------------------------------------------------------


class ActionTriggered(Event):
    """A viewer triggered an action, e.g. by redeeming a reward or typing a command."""

    action: str
    """Fully qualified action key: ``<feature>.<action>``."""
    viewer: Viewer
    source: TriggerKind
    user_input: str | None = None
    redemption_id: str | None = None
    """Set for channel point redemptions; needed to fulfill or refund them."""
    chat_message_id: str | None = None
    """Set for chat commands; lets the handler reply to that message."""
    args: dict[str, str] = Field(default_factory=dict)
    """The ``args`` of the trigger that was used, as configured."""


class ActionTriggerBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: str
    trigger: TriggerSpec


class CompleteRedemption(Command):
    """Fulfill a channel point redemption, or cancel it (which refunds the points)."""

    redemption_id: str
    outcome: Literal["fulfilled", "canceled"]


class SendChatMessage(Command):
    text: str
    reply_to_message_id: str | None = None


# --- The channel ---------------------------------------------------------


class BroadcasterIdentified(Event):
    """The streaming platform account the system acts for (the channel owner) is known.

    Published by a platform gateway after it signs in, and again on
    :class:`BroadcasterRequested`. The game host treats this account as an admin.
    """

    broadcaster: Viewer
    channel_points: bool | None = None
    """Whether the channel can have channel point rewards; ``None`` if that isn't known."""


class BroadcasterRequested(Event):
    """Someone needs the broadcaster; a signed-in gateway answers with BroadcasterIdentified."""


# --- Feature settings ------------------------------------------------------

type SettingsPath = tuple[str | int, ...]
"""A location inside a feature's ``settings`` table, e.g. ``("cards", 3, "damage")``."""


class SettingsProblem(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    path: SettingsPath
    message: str


class FeatureSettingsRequested(Event):
    """A feature wants its editable settings (as saved, not as running); whoever owns the
    configuration (the manager) answers with :class:`FeatureSettingsReported`."""

    feature: str


class FeatureSettingsReported(Event):
    request_id: UUID
    """``message_id`` of the request."""
    feature: str
    settings: dict[str, JsonValue] | None
    """The effective ``[settings]`` table (all layers); ``None`` if there is no such feature."""
    version: str
    """Pass back when saving; a save against an older version is refused."""
    error: str | None = None
    """Why the saved settings are invalid right now, if they are."""
    locked: tuple[SettingsPath, ...] = ()
    """Paths set in a local file or environment variable: saving can't change them."""
    triggers: dict[str, tuple[TriggerSpec, ...]] = Field(default_factory=dict)
    """The effective triggers of each action, by the action's name without the feature
    (``open_pack``). Empty while the saved configuration is invalid (see ``error``)."""
    locked_triggers: tuple[str, ...] = ()
    """Actions whose triggers are set in a local file or environment variable."""


class SaveFeatureSettings(Command):
    """Write a feature's whole ``settings`` table to its config file; answered with
    :class:`FeatureSettingsSaved`. Takes effect when the system is restarted."""

    feature: str
    settings: dict[str, JsonValue]
    version: str


class SaveFeatureTriggers(Command):
    """Write all triggers of one of a feature's actions to its config file; answered with
    :class:`FeatureSettingsSaved`. Takes effect when the system is restarted."""

    feature: str
    action: str
    """Without the feature: ``open_pack``."""
    triggers: tuple[TriggerSpec, ...]
    version: str


class FeatureSettingsSaved(Event):
    request_id: UUID
    """``message_id`` of the :class:`SaveFeatureSettings` or :class:`SaveFeatureTriggers`."""
    feature: str
    outcome: Literal["saved", "unchanged", "invalid", "stale"]
    """``stale``: the file changed since the settings were read; read them again."""
    message: str = ""
    problems: tuple[SettingsProblem, ...] = ()
    """Paths are relative to what was saved: the ``settings`` table or the list of triggers."""
    version: str | None = None
    """The new version (after ``saved`` or ``unchanged``)."""


class FeatureSetupReported(Event):
    """A feature has a guided setup (``FeatureContext.guided_setup``), and this is its state.

    Published by the game host whenever it starts, and again when the state changes."""

    feature: str
    title: str
    page: str
    """Path of the setup in the player page's admin area: ``/admin/setup/<feature>``."""
    ready: bool
    """Whether the feature can be used; ``False``: something still has to be set up."""


# --- Scenes and scenarios ----------------------------------------------


class SceneChanged(Event):
    """The streaming software switched to another scene (or reports the current one)."""

    scene: str


class CurrentSceneRequested(Event):
    """Someone needs the current scene; a connected scene source answers with SceneChanged."""


class ScenarioChanged(Event):
    """The active scenario or its available actions changed (or are being reported). ``None``: no
    scenario is active.

    Gateways make exactly these triggers available on their platform and disable all others.
    """

    scenario: str | None
    actions: tuple[str, ...]
    """Fully qualified keys of all actions available now, with or without triggers: those the
    scenario offers, without those their feature has switched off."""
    bindings: tuple[ActionTriggerBinding, ...]


class CurrentScenarioRequested(Event):
    """Someone needs the active scenario; the game host answers with ScenarioChanged."""


# --- Presentation --------------------------------------------------------


class PlayCue(Command):
    """Ask the overlay to play a cue. ``data`` is passed to the cue's template."""

    cue: str
    """Fully qualified cue key: ``<feature>.<cue>``."""
    data: dict[str, JsonValue] = Field(default_factory=dict)
    duration_ms: int | None = Field(default=None, ge=0)
    """How long to show it; ``None``: the cue's configured ``duration_ms``."""


class CueClock(BaseModel):
    """The time a live cue is at. Between two messages, whoever shows it lets it run on."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    time: float
    """Seconds. Never goes back within one live cue."""
    running: bool = True
    """``False``: paused at ``time``."""


class LiveCueStarted(Event):
    """Something that changes while it is shown and has no fixed end is on the overlay now.

    Also the answer to :class:`LiveCuesRequested`, then with the state of that moment."""

    live_cue: str
    """Identifies this showing of the cue in the messages that follow."""
    cue: str
    """Fully qualified key: ``<feature>.<live cue>``."""
    state: dict[str, JsonValue] = Field(default_factory=dict)
    """Everything needed to show it. Passed to the cue's script."""
    clock: CueClock | None = None


class LiveCueUpdated(Event):
    live_cue: str
    changes: dict[str, JsonValue] = Field(default_factory=dict)
    """Changes to the state as a JSON merge patch: tables are merged, ``None`` removes a key."""
    events: tuple[dict[str, JsonValue], ...] = ()
    """What happened, for effects. Not part of the state: a page opened later never gets them."""
    clock: CueClock | None = None
    """``None``: it runs on as before."""


class LiveCueEnded(Event):
    live_cue: str
    changes: dict[str, JsonValue] = Field(default_factory=dict)
    """Last changes to the state, e.g. a result to show at the end."""


class LiveCuesRequested(Event):
    """An overlay started; whoever has a live cue answers with :class:`LiveCueStarted`."""


class OverlayReported(Event):
    """A feature overlay shows something new, or :class:`OverlaysRequested` was answered."""

    overlay: str
    """Fully qualified key: ``<feature>.<overlay>``."""
    run: str
    """Another one whenever something new begins. Its clock starts again then."""
    state: dict[str, JsonValue] = Field(default_factory=dict)
    """Everything needed to draw it. Empty: nothing is shown."""
    clock: CueClock | None = None


class OverlayUpdated(Event):
    """What a feature overlay shows has changed."""

    overlay: str
    run: str
    changes: dict[str, JsonValue] = Field(default_factory=dict)
    """Changes to the state as a JSON merge patch: tables are merged, ``None`` removes a key."""
    events: tuple[dict[str, JsonValue], ...] = ()
    """What happened, for effects. Not part of the state: a page opened later never gets them."""
    clock: CueClock | None = None
    """``None``: it runs on as before."""


class OverlaysRequested(Event):
    """The overlay service started; every feature overlay in use answers with
    :class:`OverlayReported`, and the game host with a :class:`StageChanged` per stage."""


class OverlayPagesChanged(Event):
    """The number of open pages (OBS Browser Sources, browser tabs) of an overlay changed."""

    count: int
    overlay: str | None = None
    """A feature overlay, ``<feature>.<overlay>``. ``None``: the general overlay."""


class StageShow(BaseModel):
    """Something that has booked a stage, or waits for it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    show: str
    """Identifies this booking."""
    overlay: str
    """Where it is shown: ``<feature>.<overlay>``."""
    title: str
    """What it is, for the streamer."""
    since: datetime
    """When it started, or when it began to wait."""


class StageChanged(Event):
    """Who has a stage, and who waits for it. Only one show at a time is on a stage."""

    stage: str
    running: StageShow | None = None
    waiting: tuple[StageShow, ...] = ()
    """In the order they get their turn."""


class CancelShow(Command):
    """End the show that is on a stage now, e.g. because it hangs."""

    stage: str
    show: str
    """Does nothing if another show is on the stage by now."""


class PlayerLoggedIn(Event):
    """Somebody logged in to the player page."""

    viewer: Viewer
    from_internet: bool
    """At the page's address on the internet (an HTTPS ``public_url``)."""


# --- System --------------------------------------------------------------

type ServiceState = Literal["stopped", "running", "stopping", "failed"]


class ServiceStateChanged(Event):
    service: str
    state: ServiceState
    error: str | None = None


type ConnectionState = Literal["connected", "disconnected"]


class RestartSystem(Command):
    """Stop every service and start the system again with the saved configuration.

    The manager only takes the request while handling this and restarts afterwards, because
    whoever asked is stopped too."""

    requested_by: str
    """Who asked, for the log."""


class ConnectionStateChanged(Event):
    """A service's connection to an outside system came up or went down.

    Published on every change and on every failed retry, so the operator sees when the next
    attempt is due. Services reconnect on their own; nobody has to react to this.
    """

    service: str
    target: str
    """What the connection goes to, for humans, e.g. ``OBS at ws://127.0.0.1:4455``."""
    state: ConnectionState
    detail: str | None = None
    """Why it is disconnected."""
    retry_in_seconds: float | None = None
    """When the next attempt is due; ``None`` while connected or if it won't retry."""


class OperatorPromptRaised(Event):
    """A service needs the operator (the streamer) to do something, e.g. confirm a login.

    Shown prominently by the manager UI until a matching :class:`OperatorPromptCleared`.
    """

    key: str
    """Identifies the prompt, e.g. ``twitch.login``. Raising it again replaces it."""
    service: str
    text: str
    url: str | None = None
    """Where the operator should go, if anywhere."""


class OperatorPromptCleared(Event):
    """The prompt ``key`` is done or no longer relevant."""

    key: str
