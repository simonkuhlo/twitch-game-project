"""What the manager UI receives: HTTP response bodies and WebSocket messages.

This is the contract between the server and the browser. The frontend documents the same
shapes as JSDoc types (``web/static/types.js``); a change here changes them too.

WebSocket messages (:data:`UiMessage`) are told apart by ``type``:

- ``history``: what happened before the page connected (sent once, first)
- ``state``: a full :class:`StateSnapshot`, sent after ``history`` and on every change
- ``message``: a bus message (:class:`MessageEntry`)
- ``log``: a log line (:class:`LogEntry`)

Errors always have one shape, :class:`ApiError`: ``{"detail": "...", "errors": [...]}``.
"""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tg_contracts import ConnectionState, ServiceState
from tg_runtime import LogValue

type PathPart = str | int
"""One step of a path into a config value: a table key or a list index."""


class _Wire(BaseModel):
    model_config = ConfigDict(frozen=True)


# --- state ---------------------------------------------------------------------------


class SystemInfo(_Wire):
    built: bool
    """Whether a system is built (false while the configuration is invalid)."""
    config_error: str | None
    config_changed: bool
    """Settings were saved after the current system was built: a restart applies them."""


class ConnectionInfo(_Wire):
    target: str
    state: ConnectionState
    detail: str | None
    retry_in_seconds: float | None
    created_at: datetime


class ServiceInfo(_Wire):
    name: str
    state: ServiceState
    error: str | None
    connections: list[ConnectionInfo]


class ScenarioInfo(_Wire):
    """The last reported scenario; ``name`` is ``None`` when no scenario is active."""

    name: str | None
    actions: list[str]


class PromptInfo(_Wire):
    """Something the streamer must do (an ``OperatorPromptRaised``)."""

    key: str
    service: str
    text: str
    url: str | None


class AccountInfo(_Wire):
    """The channel a platform gateway is signed in to."""

    name: str
    channel_points: bool | None
    """Whether it can have channel point rewards; ``None`` if unknown."""


class WebUiInfo(_Wire):
    """A web UI that belongs to the system."""

    name: str
    url: str


class FeatureSetupInfo(_Wire):
    """A feature that has a guided setup (a ``FeatureSetupReported``)."""

    feature: str
    title: str
    ready: bool


class OverlayInfo(_Wire):
    """An overlay a streamer can add to OBS."""

    key: str | None
    """``<feature>.<overlay>``. ``None``: the general overlay."""
    title: str
    url: str
    pages: int
    """Open pages of it (OBS Browser Sources, browser tabs)."""
    stage: str | None
    """``None`` for the general overlay, which has none."""


class ShowInfo(_Wire):
    """Something that has a stage, or waits for it."""

    show: str
    title: str
    overlay: str
    since: datetime


class StageInfo(_Wire):
    stage: str
    running: ShowInfo | None
    waiting: list[ShowInfo]
    """In the order they get their turn."""


class StateSnapshot(_Wire):
    type: Literal["state"] = "state"
    system: SystemInfo
    services: list[ServiceInfo]
    scenario: ScenarioInfo | None
    prompts: list[PromptInfo]
    web_uis: list[WebUiInfo]
    account: AccountInfo | None
    """``None`` while no gateway is signed in."""
    overlays: list[OverlayInfo]
    """The general overlay first, then those of the features. Empty if no system is built."""
    stages: list[StageInfo]
    """By name; empty while the game isn't running."""
    internet_login: str | None
    """Who logged in to the player page at its internet address last, since the system was
    built. ``None``: nobody yet."""
    feature_setups: list[FeatureSetupInfo]
    """The guided setups of the running features."""
    setup_finished: bool
    """Whether the guided setup was finished or dismissed; until then ``/`` opens it."""


# --- events and log lines ------------------------------------------------------------


class MessageEntry(_Wire):
    """A message that went over the bus."""

    type: Literal["message"] = "message"
    kind: Literal["command", "event"]
    name: str
    time: datetime
    data: dict[str, JsonValue]


class LogEntry(_Wire):
    type: Literal["log"] = "log"
    time: float
    """Unix time."""
    level: str
    logger: str
    text: str
    fields: dict[str, LogValue]


type HistoryEntry = Annotated[MessageEntry | LogEntry, Field(discriminator="type")]


class History(_Wire):
    type: Literal["history"] = "history"
    entries: list[HistoryEntry]


type UiMessage = Annotated[
    History | StateSnapshot | MessageEntry | LogEntry, Field(discriminator="type")
]
"""Everything the WebSocket sends."""


# --- settings ------------------------------------------------------------------------


class SectionSummary(_Wire):
    key: str
    """``obs``, ``features/cards``: also the URL part (``/api/config/features/cards``)."""
    title: str
    applies: str
    """When saved changes take effect."""


class OverrideInfo(_Wire):
    path: list[PathPart]
    source: str
    """The file or environment variable prefix the value comes from: read-only in the UI."""


class SectionDetails(SectionSummary):
    """One config section as the settings form needs it."""

    file: str
    schema_: dict[str, JsonValue] = Field(alias="schema")
    """The section model's JSON schema (``model_json_schema()``)."""
    value: JsonValue
    error: str | None
    """Why the current values are invalid, if they are."""
    overrides: list[OverrideInfo]
    secrets: list[list[PathPart]]
    version: str
    """Send it back when saving; a save against an older version is refused (409)."""

    model_config = ConfigDict(frozen=True, populate_by_name=True, serialize_by_alias=True)


class SaveRequest(BaseModel):
    value: JsonValue
    version: str
    replace: bool = False
    """Write a new file instead of changing the current one (after a *replace* import)."""


class SaveResult(SectionDetails):
    changed: list[list[PathPart]]
    """The paths that were written; empty if nothing changed."""


type ImportMode = Literal["add", "override", "replace"]


class ImportRequest(BaseModel):
    text: str
    """The exported file's contents."""
    mode: ImportMode


class ImportResult(_Wire):
    """An import into one section, not saved yet: the form shows ``value`` as unsaved."""

    value: JsonValue
    replace: bool
    """Send it back with the save (``SaveRequest.replace``)."""
    changed: list[list[PathPart]]
    warnings: list[str]


class ImportAllRequest(ImportRequest):
    apply: bool = False
    """False: only report what would change. True: save it."""
    versions: dict[str, str] = {}
    """With ``apply``: the section versions from the preview; a section changed since is
    refused (409)."""


class SectionChanges(_Wire):
    key: str
    title: str
    changed: list[list[PathPart]]
    warnings: list[str]
    version: str


class ImportAllResult(_Wire):
    sections: list[SectionChanges]
    warnings: list[str]
    applied: bool


# --- stages --------------------------------------------------------------------------


class CancelRequest(BaseModel):
    show: str
    """Another show that has the stage by now is left alone."""


# --- guided setup --------------------------------------------------------------------


class ObsSetup(_Wire):
    enabled: bool
    host: str
    port: int
    has_password: bool
    """The password itself is never sent."""


class TwitchSetup(_Wire):
    enabled: bool
    client_id: str | None
    """The project's own application, if there is one: then nobody has to register one."""
    redirect_urls: list[str]
    """What an own application needs as OAuth Redirect URLs."""


class InternetSetup(_Wire):
    address: str | None
    """The HTTPS ``public_url``. ``None``: the player page isn't on the internet."""
    port: int
    """The player page's port: the only one a tunnel may publish."""
    dev_login: bool
    """On, it has to be turned off first."""
    admin_from_internet: bool


class SetupDetails(_Wire):
    """The settings the setup page shows (``GET /api/setup``)."""

    obs: ObsSetup
    scenarios: dict[str, list[str]]
    """Scenario name → its scenes."""
    fallback: str | None
    twitch: TwitchSetup
    internet: InternetSetup


class ObsSetupRequest(BaseModel):
    host: str = Field(min_length=1)
    port: int = Field(ge=1, le=65535)
    password: str | None = Field(default=None, repr=False)
    """Omitted: keep the saved one."""


class ObsScenesInfo(_Wire):
    scenes: list[str]
    current: str | None


class ScenesRequest(BaseModel):
    scenario: str
    scenes: list[str]


class FallbackRequest(BaseModel):
    scenario: str | None


class OverlayRequest(BaseModel):
    scene: str
    overlay: str | None = None
    """``<feature>.<overlay>``. Omitted: the general overlay."""


class OverlayResult(_Wire):
    outcome: Literal["added", "reused", "exists"]


class TwitchSetupRequest(BaseModel):
    client_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{5,64}$")
    """Omitted: keep the current one."""


class AdminLinkRequest(BaseModel):
    feature: str | None = None
    """Open this feature's guided setup. Omitted: the start of the admin area."""


class AdminLink(_Wire):
    url: str
    """Opens the admin area once, on this computer, for a short time."""


class InternetRequest(BaseModel):
    address: str = Field(min_length=1, max_length=300)
    """``game.example.com`` or ``https://game.example.com``."""


type Reached = Literal[
    "reached",
    "unknown_address",
    "no_https",
    "unreachable",
    "no_tunnel",
    "game_not_found",
    "wrong_port",
    "other_game",
    "other_site",
]
"""Where the public address leads: to this game, or why not (explained in ``internet.js``)."""


class InternetCheck(_Wire):
    address: str
    outcome: Reached
    status: int | None = None
    """The HTTP status, if something answered."""
    admin_open: bool | None = None
    """Whether admins can use the admin area there; only known when ``reached``."""


# --- errors --------------------------------------------------------------------------


class FieldError(_Wire):
    path: list[PathPart]
    message: str


class ApiError(_Wire):
    """The body of every error response."""

    detail: str
    errors: list[FieldError] = []
    """Problems at specific places, e.g. settings fields that failed validation."""
