"""Feature overlays: what each of them shows now, and the messages to its pages."""

import logging
from collections.abc import Awaitable, Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from tg_contracts import OverlayClock, OverlayReported, OverlayUpdated, StageChanged
from tg_overlay.broadcaster import Broadcaster
from tg_runtime import OverlayConfig, RunningClock, merge_patch

logger = logging.getLogger(__name__)


class _Wire(BaseModel):
    model_config = ConfigDict(frozen=True)


class OverlayNow(_Wire):
    """The first message to every page, and whenever something new is shown: all there is."""

    type: Literal["overlay"] = "overlay"
    script_url: str
    assets_url: str
    buffer_ms: int
    run: str
    state: dict[str, JsonValue]
    clock: OverlayClock | None
    stage_taken: bool


class OverlayChange(_Wire):
    type: Literal["update"] = "update"
    changes: dict[str, JsonValue]
    events: tuple[dict[str, JsonValue], ...]
    clock: OverlayClock | None


class StageTaken(_Wire):
    type: Literal["stage"] = "stage"
    taken: bool


@dataclass
class FeatureOverlay:
    """One overlay with its open pages. Keeps only the state, not what led to it."""

    key: str
    config: OverlayConfig
    pages: Broadcaster = field(init=False)
    run: str = ""
    state: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    clock: RunningClock | None = None
    stage_taken: bool = False
    """Another overlay has this one's stage."""

    @property
    def feature(self) -> str:
        return self.key.partition(".")[0]

    @property
    def path(self) -> str:
        """The address of its page: ``/o/<feature>/<overlay>``."""
        return f"/o/{self.key.replace('.', '/', 1)}"

    @property
    def title(self) -> str:
        return self.config.title or self.key.replace(".", ": ", 1)

    def now(self) -> OverlayNow:
        assets_url = f"/assets/{self.feature}"
        return OverlayNow(
            script_url=f"{assets_url}/{self.config.script}",
            assets_url=assets_url,
            buffer_ms=self.config.buffer_ms,
            run=self.run,
            state=self.state,
            clock=None if self.clock is None else self.clock.now(),
            stage_taken=self.stage_taken,
        )


class FeatureOverlays:
    """All feature overlays, by key (``<feature>.<overlay>``)."""

    def __init__(
        self,
        configs: Mapping[str, OverlayConfig],
        on_pages: Callable[[int, str], Awaitable[None]],
    ) -> None:
        """``on_pages`` is told the number of pages and the overlay whenever it changes."""
        self._overlays: dict[str, FeatureOverlay] = {}
        for key, config in configs.items():
            self._overlays[key] = self._create(key, config, on_pages)
        self._warned: str | None = None

    @staticmethod
    def _create(
        key: str, config: OverlayConfig, on_pages: Callable[[int, str], Awaitable[None]]
    ) -> FeatureOverlay:
        async def changed(count: int) -> None:
            await on_pages(count, key)

        overlay = FeatureOverlay(key, config)
        overlay.pages = Broadcaster(overlay.now, changed)
        return overlay

    def __iter__(self) -> Iterator[FeatureOverlay]:
        return iter(self._overlays.values())

    def get(self, key: str) -> FeatureOverlay | None:
        return self._overlays.get(key)

    async def on_reported(self, event: OverlayReported) -> None:
        overlay = self._overlays.get(event.overlay)
        if overlay is None:
            logger.warning("No configured overlay %s", event.overlay)
            return
        overlay.run = event.run
        overlay.state = event.state
        overlay.clock = None if event.clock is None else RunningClock(event.clock)
        overlay.pages.send(overlay.now())

    async def on_updated(self, event: OverlayUpdated) -> None:
        overlay = self._overlays.get(event.overlay)
        if overlay is None or overlay.run != event.run:
            return  # the report with the whole state is still to come
        overlay.state = merge_patch(overlay.state, event.changes)
        if event.clock is not None:
            overlay.clock = RunningClock(event.clock)
        overlay.pages.send(
            OverlayChange(changes=event.changes, events=event.events, clock=event.clock)
        )

    async def on_stage(self, event: StageChanged) -> None:
        running = event.running
        for overlay in self._overlays.values():
            if overlay.config.stage != event.stage:
                continue
            taken = running is not None and running.overlay != overlay.key
            if taken != overlay.stage_taken:
                overlay.stage_taken = taken
                overlay.pages.send(StageTaken(taken=taken))
        if running is None or running.show == self._warned:
            return
        shown_on = self._overlays.get(running.overlay)
        if shown_on is not None and shown_on.pages.connection_count == 0:
            self._warned = running.show
            logger.warning(
                "%r started, but no page of the overlay %s is open", running.title, running.overlay
            )

    def clear(self) -> None:
        """Forget what is shown; whoever shows it is asked again after the next start."""
        for overlay in self._overlays.values():
            overlay.run, overlay.state, overlay.clock = "", {}, None
            overlay.stage_taken = False
