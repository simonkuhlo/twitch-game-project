"""A fight on the ``combat`` overlay, while it has the stage."""

from collections.abc import Mapping, Sequence
from uuid import uuid4

from pydantic import JsonValue

from tg_feature_cards.combat_overlay.description import FightEvent, FightView
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext, Stopwatch

OVERLAY = "combat"
"""The name in ``[overlays.*]``. Everything about fights is shown on it, or on its stage."""


class FightShow:
    """Keeps what there is to show, and tells the overlay what has changed. A fight may begin
    before it has the stage: then nobody sees it until :meth:`enter`."""

    def __init__(
        self, ctx: FeatureContext[CardsSettings], watch: Stopwatch, first: FightView
    ) -> None:
        """``watch``: all times of the fight are seconds on it."""
        self._overlay = ctx.overlay(OVERLAY)
        self._watch = watch
        self._id = uuid4().hex
        self.now = first
        self.on_stage = False

    async def enter(self) -> None:
        """Show it as it is now. Only while it has the stage."""
        await self._overlay.show(self._state(), clock=self._watch.clock())
        self.on_stage = True
        await self._send(())  # what has changed meanwhile

    async def update(self, now: FightView, events: Sequence[FightEvent] = ()) -> None:
        self.now = now
        await self._send(events)

    async def leave(self) -> None:
        """Take it off the overlay."""
        self.on_stage = False
        await self._overlay.clear()

    async def _send(self, events: Sequence[FightEvent]) -> None:
        if not self.on_stage:
            return
        changes = _changes(self._overlay.state, self._state())
        if changes.keys() - {"time"} or events:
            await self._overlay.update(
                changes,
                events=[event.model_dump(mode="json") for event in events],
                clock=self._watch.clock(),
            )

    def _state(self) -> dict[str, JsonValue]:
        return {"fight": self._id, **self.now.model_dump(mode="json", exclude_none=True)}


def _changes(old: Mapping[str, JsonValue], new: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The merge patch (:func:`tg_runtime.merge_patch`) that makes ``new`` of ``old``."""
    changes: dict[str, JsonValue] = {key: None for key in old if key not in new}
    for key, value in new.items():
        before = old.get(key)
        if value == before:
            continue
        if isinstance(value, dict) and isinstance(before, dict):
            changes[key] = _changes(before, value)
        else:
            changes[key] = value
    return changes
