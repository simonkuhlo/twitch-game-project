"""What live cues are shown now, and the messages that tell the overlay pages about them."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from tg_contracts import CueClock, LiveCueEnded, LiveCueStarted, LiveCueUpdated
from tg_runtime import RunningClock, merge_patch


class _Wire(BaseModel):
    model_config = ConfigDict(frozen=True)


class LiveCueScript(_Wire):
    """How a live cue is drawn, from its configuration."""

    script_url: str
    assets_url: str
    buffer_ms: int


class LiveStart(LiveCueScript):
    """A live cue with its state now. For a cue the page already shows, this replaces the state."""

    type: Literal["live_start"] = "live_start"
    id: str
    cue: str
    state: dict[str, JsonValue]
    clock: CueClock | None


class LiveCuesNow(_Wire):
    """The first message to every page: all live cues there are. The page removes any other."""

    type: Literal["live_cues"] = "live_cues"
    cues: tuple[LiveStart, ...]


class LiveUpdate(_Wire):
    type: Literal["live_update"] = "live_update"
    id: str
    changes: dict[str, JsonValue]
    events: tuple[dict[str, JsonValue], ...]
    clock: CueClock | None


class LiveEnd(_Wire):
    type: Literal["live_end"] = "live_end"
    id: str
    changes: dict[str, JsonValue] = Field(default_factory=dict)


@dataclass
class _Shown:
    cue: str
    script: LiveCueScript
    state: dict[str, JsonValue]
    clock: RunningClock | None


class LiveCues:
    """The current state of every live cue, for pages that open later.

    Only the state is kept, not what led to it, so this doesn't grow with a cue's length."""

    def __init__(self) -> None:
        self._shown: dict[str, _Shown] = {}

    def start(self, event: LiveCueStarted, script: LiveCueScript) -> LiveStart:
        clock = None if event.clock is None else RunningClock(event.clock)
        self._shown[event.live_cue] = _Shown(event.cue, script, event.state, clock)
        return self._message(event.live_cue)

    def update(self, event: LiveCueUpdated) -> LiveUpdate | None:
        """``None`` for a cue that isn't shown, e.g. because its script is missing."""
        shown = self._shown.get(event.live_cue)
        if shown is None:
            return None
        shown.state = merge_patch(shown.state, event.changes)
        if event.clock is not None:
            shown.clock = RunningClock(event.clock)
        return LiveUpdate(
            id=event.live_cue, changes=event.changes, events=event.events, clock=event.clock
        )

    def end(self, event: LiveCueEnded) -> LiveEnd | None:
        if self._shown.pop(event.live_cue, None) is None:
            return None
        return LiveEnd(id=event.live_cue, changes=event.changes)

    def clear(self) -> None:
        self._shown.clear()

    def now(self) -> LiveCuesNow:
        return LiveCuesNow(cues=tuple(self._message(live_cue) for live_cue in self._shown))

    def _message(self, live_cue: str) -> LiveStart:
        shown = self._shown[live_cue]
        return LiveStart(
            **dict(shown.script),
            id=live_cue,
            cue=shown.cue,
            state=shown.state,
            clock=None if shown.clock is None else shown.clock.now(),
        )
