"""Boss fights that follow the scene: they open, pause and go on when the streamer switches.

Entering a boss scene opens the sign-up, or continues the fight that leaving it has paused.
What an admin does wins: a fight they paused stays paused, and one they continued goes on.

OBS reports the scene again whenever it reconnects, so only a switch from another scene to a boss
scene, or back, counts. The time between the two is one visit.
"""

import logging
from collections.abc import Awaitable, Callable

from tg_contracts import SceneChanged
from tg_feature_cards.bosses.fight import BossFightRefused, BossFights
from tg_feature_cards.bosses.settings import BossFightSceneSettings
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext

logger = logging.getLogger(__name__)


class BossFightScenes:
    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        fights: BossFights,
        settings: BossFightSceneSettings,
        *,
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._ctx = ctx
        self._fights = fights
        self._settings = settings
        self._now = now
        self._sleep = sleep
        self._inside = False
        """Whether a boss scene is live."""
        self._entered_late = False
        """This visit began while the result of the last fight was still shown."""
        self._last_end: float | None = None
        """When the last fight ended that wasn't cancelled."""
        self._turn = 0
        """Changes with every switch and every end of a fight: what was planned before is off."""

    async def follow(self) -> None:
        """Follow the scene from now on. Not before the setup of the fight is loaded: until then,
        none can be opened. The host asks for the current scene after this."""
        if self._settings.names:
            self._fights.on_end = self._fight_ended
            self._ctx.subscribe(SceneChanged, self._on_scene)

    async def _on_scene(self, event: SceneChanged) -> None:
        inside = event.scene in self._settings.names
        if inside == self._inside:
            return
        self._inside = inside
        self._entered_late = False
        self._turn += 1
        if inside:
            await self._enter(event.scene)
        else:
            await self._leave(event.scene)

    async def _enter(self, scene: str) -> None:
        if self._fights.auto_paused:
            logger.info("Scene %r continues the boss fight", scene)
            await self._fights.resume()
            return
        match self._fights.status().phase:
            case "none":
                self._begin_visit()
            case "over":
                self._entered_late = True
            case _:
                pass  # an admin has opened one, it is this visit's fight

    async def _leave(self, scene: str) -> None:
        if not await self._fights.auto_pause():
            return
        logger.info("Scene %r pauses the boss fight", scene)
        if self._settings.cancel_after_seconds is not None:
            self._ctx.spawn(
                self._cancel_after(self._settings.cancel_after_seconds, self._turn),
                name="boss_fight_away",
            )

    def _fight_ended(self, completed: bool) -> None:
        self._turn += 1
        if completed:
            self._last_end = self._now()
        if not self._inside:
            return
        if self._entered_late:
            self._entered_late = False
            self._begin_visit()
        elif completed and self._settings.next_fight == "repeat":
            self._open_after(self._break_left())

    def _begin_visit(self) -> None:
        """Open its first fight, if there may be one."""
        left = self._break_left()
        match self._settings.next_fight:
            case "on_entry":
                self._open_after(0)
            case "on_entry_after_break" if left > 0:
                logger.info("No boss fight this time: the break lasts %.0f more seconds", left)
            case _:
                self._open_after(left)

    def _break_left(self) -> float:
        if self._last_end is None:
            return 0
        return max(self._last_end + self._settings.break_seconds - self._now(), 0)

    def _open_after(self, seconds: float) -> None:
        # In the background: opening waits for refunds on Twitch, and OBS must not wait for that.
        self._ctx.spawn(self._open(seconds, self._turn), name="boss_fight_scene")

    async def _open(self, seconds: float, turn: int) -> None:
        if seconds > 0:
            await self._sleep(seconds)
        if self._turn != turn:
            return
        try:
            await self._fights.open_now()
        except BossFightRefused as refused:
            logger.warning("The scene can't open a boss fight: %s", refused)

    async def _cancel_after(self, seconds: float, turn: int) -> None:
        await self._sleep(seconds)
        if self._turn == turn and self._fights.auto_paused:
            logger.info("Nobody came back to the boss fight for %g seconds: cancelled", seconds)
            self._fights.cancel()
