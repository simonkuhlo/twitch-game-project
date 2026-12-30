"""The boss fight as it is now, for the admin area."""

from typing import Literal

from pydantic import BaseModel


class BossFighterStatus(BaseModel):
    id: str
    name: str
    character: str
    """Name of their character."""
    health: float | None
    """``None`` before the fight."""
    max_health: float | None


class BossFightStatus(BaseModel):
    boss: str | None
    """Name of the boss, now or in the next fight; ``None``: there is no setup that works, so
    there can't be a boss fight."""
    phase: Literal["none", "sign_up", "waiting", "fight", "over"]
    """``waiting``: something else has the stage. ``over``: the result is shown, or it is just being
    cancelled; the next fight is possible once this is ``none``."""
    paused: bool = False
    auto_paused: bool = False
    """Paused by leaving the boss scene: it goes on when the streamer is back."""
    seconds_left: float | None = None
    """Until the fight starts, or until its time limit."""
    boss_health: float | None = None
    boss_max_health: float | None = None
    fighters: list[BossFighterStatus] = []
    """The viewers, in the order they joined."""
    allies: list[BossFighterStatus] = []
    """Who else fights on their side."""
    places: int
    """``max_fighters``."""
