"""Feature-agnostic messages: the vocabulary infrastructure and features share.

None of these name a specific feature. Features are identified only by keys,
e.g. the action key ``looter.open_chest`` or the cue key ``looter.item_found``.
"""

from typing import Literal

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


class ActionTriggerBinding(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    action: str
    trigger: TriggerSpec


class SyncTriggers(Command):
    """Make exactly these triggers available on the platforms; remove/disable all others."""

    bindings: tuple[ActionTriggerBinding, ...]


class CompleteRedemption(Command):
    """Fulfill a channel point redemption, or cancel it (which refunds the points)."""

    redemption_id: str
    outcome: Literal["fulfilled", "canceled"]


class SendChatMessage(Command):
    text: str
    reply_to_message_id: str | None = None


# --- Presentation --------------------------------------------------------


class PlayCue(Command):
    """Ask the overlay to play a cue. ``data`` is passed to the cue's template."""

    cue: str
    """Fully qualified cue key: ``<feature>.<cue>``."""
    data: dict[str, JsonValue] = Field(default_factory=dict)


# --- System --------------------------------------------------------------

type ServiceState = Literal["stopped", "running", "stopping", "failed"]


class ServiceStateChanged(Event):
    service: str
    state: ServiceState
    error: str | None = None
