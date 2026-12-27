"""What the overlay shows of a boss fight: the state and the events of the ``boss_fight`` live cue.

The cue lasts from the sign-up to the result. Its script (``assets/cues/boss_fight.js``) decides
what everything looks like; this module says who is there, how they are and what happened when.
Only what has changed since the last time is sent. The data is described in docs/cues.md.
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import JsonValue

from tg_feature_cards.domain.combat import (
    ActionUsed,
    Attack,
    Combat,
    Combatant,
    DamageDealt,
    Died,
    FighterJoined,
    Healed,
    HealthCapped,
    HealthSet,
    TimelineEvent,
)
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureContext, LiveCue, Stopwatch

LIVE_CUE = "boss_fight"

type Phase = Literal["sign_up", "waiting", "fight"]
type Outcome = Literal["won", "lost", "time_up", "draw", "nobody", "cancelled"]


class BossFightStage:
    """One boss fight on the overlay."""

    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        game: CardsGame,
        boss: Combatant,
        allies: Sequence[Combatant],
        watch: Stopwatch,
    ) -> None:
        """``watch``: started with the sign-up. All times of the cue are seconds on it."""
        self._ctx = ctx
        self._game = game
        self._settings = game.boss_fight
        self._boss = boss
        self._allies = allies
        self._watch = watch
        self._cue: LiveCue | None = None

    async def open(self) -> None:
        """Show the sign-up."""
        state = self._state("sign_up", self._settings.sign_up_seconds, [], {})
        clock = self._watch.clock()
        self._cue = await self._ctx.start_live_cue(LIVE_CUE, clock=clock, **state)

    async def show(self, phase: Phase, *, until: float | None, team: Iterable[Combatant]) -> None:
        """Before the fight. ``until``: when this phase ends, if that is known."""
        await self._update(self._state(phase, until, team, {}))

    async def show_fight(
        self, combat: Combat, *, started: float, team: Iterable[Combatant]
    ) -> None:
        """The fight as it is now, and what has happened in it since the last call.
        ``started``: when combat time 0 was."""
        until = started + combat.rules.time_limit
        events = [self._event(event, started) for event in combat.take_events()]
        await self._update(
            self._state("fight", until, team, combat.health()),
            [event for event in events if event is not None],
        )

    async def end(self, outcome: Outcome) -> None:
        """Show how it ended. The script removes the cue after ``outro_ms``."""
        if self._cue is None:
            return
        text: str = getattr(self._settings.overlay.texts, outcome)
        headline = text.format(boss=self._boss.name)
        await self._cue.end(
            {
                "phase": "over",
                "outcome": outcome,
                "headline": headline,
                "until": None,
                "paused": False,
            }
        )

    async def _update(
        self, state: Mapping[str, JsonValue], events: Sequence[dict[str, JsonValue]] = ()
    ) -> None:
        if self._cue is None:
            return  # it is just being opened: the next change shows this one too
        changes = _changes(self._cue.state, state)
        if changes.keys() - {"time"} or events:
            await self._cue.update(changes, events=events, clock=self._watch.clock())

    def _state(
        self,
        phase: Phase,
        until: float | None,
        team: Iterable[Combatant],
        health: Mapping[str, tuple[float, float]],
    ) -> dict[str, JsonValue]:
        """Everything the script needs. ``health`` is empty before the fight."""
        overlay = self._settings.overlay
        fighters: dict[str, JsonValue] = {
            _viewer_key(fighter.id): self._fighter(fighter, health) for fighter in team
        }
        paused = not self._watch.running
        headline: str = overlay.texts.paused if paused else getattr(overlay.texts, phase)
        state: dict[str, JsonValue] = {
            "phase": phase,
            "headline": headline.format(boss=self._boss.name),
            "count": overlay.texts.fighters.format(
                fighters=len(fighters), places=self._settings.max_fighters
            ),
            "paused": paused,
            "time": self._time(self._watch.time),
            "boss": self._fighter(self._boss, health),
            "allies": {ally.id: self._fighter(ally, health) for ally in self._allies},
            "ally_label": overlay.texts.ally,
            "fighters": fighters,
            "detailed_fighters": overlay.detailed_fighters,
            "outro_ms": overlay.outro_ms,
        }
        if until is not None:
            state["until"] = round(until, 3)
        return state

    def _fighter(
        self, fighter: Combatant, health: Mapping[str, tuple[float, float]]
    ) -> dict[str, JsonValue]:
        shown: dict[str, JsonValue] = {
            "name": fighter.name,
            "image": self._game.image_of(fighter.character),
        }
        if fighter.id in health:
            now, most = health[fighter.id]
            shown |= {"health": round(now, 1), "max_health": round(most, 1), "alive": now > 0}
        return shown

    def _event(self, event: TimelineEvent, started: float) -> dict[str, JsonValue] | None:
        """``None``: the overlay doesn't show it."""
        shown: dict[str, JsonValue]
        match event:
            case Attack():
                shown = {
                    "type": "attack",
                    "by": self._key_of(event.fighter),
                    "fighter": self._key_of(event.target),
                    "outcome": event.outcome,
                    "amount": round(event.damage, 1),
                    "health": round(event.target_health, 1),
                }
            case ActionUsed():
                shown = {
                    "type": "action",
                    "fighter": self._key_of(event.fighter),
                    "name": self._game.card_by_id[event.card].name,
                }
            case DamageDealt():
                shown = {
                    "type": "damage",
                    "fighter": self._key_of(event.fighter),
                    "amount": round(event.damage, 1),
                    "health": round(event.health, 1),
                }
            case Healed():
                shown = {
                    "type": "heal",
                    "fighter": self._key_of(event.fighter),
                    "amount": round(event.amount, 1),
                    "health": round(event.health, 1),
                }
            case HealthSet():
                shown = {
                    "type": "saved",
                    "fighter": self._key_of(event.fighter),
                    "health": round(event.health, 1),
                }
            case HealthCapped():
                shown = {
                    "type": "capped",
                    "fighter": self._key_of(event.fighter),
                    "health": round(event.health, 1),
                }
            case Died():
                shown = {"type": "died", "fighter": self._key_of(event.fighter)}
            case FighterJoined():
                shown = {"type": "joined", "fighter": self._key_of(event.fighter.id)}
            case _:
                return None
        return {"t": self._time(started + event.t), **shown}

    def _time(self, time: float) -> float:
        """Rounded, but never later than now: while paused, the page's clock stops exactly there
        and would never reach a later time."""
        return min(round(time, 3), self._watch.time)

    def _key_of(self, fighter_id: str) -> str:
        if fighter_id == self._boss.id:
            return "boss"
        if any(ally.id == fighter_id for ally in self._allies):
            return fighter_id
        return _viewer_key(fighter_id)


def _viewer_key(viewer_id: str) -> str:
    # JavaScript sorts keys that are numbers instead of keeping the order they joined in.
    return f"viewer:{viewer_id}"


def _changes(old: Mapping[str, JsonValue], new: Mapping[str, JsonValue]) -> dict[str, JsonValue]:
    """The merge patch (:func:`tg_runtime.live_cues.merge_patch`) that makes ``new`` of ``old``."""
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
