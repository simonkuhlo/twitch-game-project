"""A fight that is already decided, as the overlay gets it: the same state and events as for one
that is running, step by step.

Unlike a running fight, it is known in advance how long everything takes: combat time runs at the
speed of ``[settings.duels.replay]``, and progress that would only flicker is told apart.
"""

import asyncio
from bisect import bisect_right
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Literal

from tg_feature_cards.combat_overlay.description import (
    AttackHappened,
    CardUsed,
    CardView,
    CardWorked,
    FighterChanged,
    FighterView,
    FightEvent,
    FightView,
    HealthChanged,
    Pace,
    Progress,
    Role,
    describe_event,
    describe_fighters,
    key_of,
)
from tg_feature_cards.combat_overlay.show import FightShow
from tg_feature_cards.combat_overlay.sprites import SPRITES_VIEW, held_images, sprite_of
from tg_feature_cards.domain import Card, WeaponCard, effect_name
from tg_feature_cards.domain.combat import (
    ActionUsed,
    Attack,
    CardBurned,
    Combatant,
    CombatResult,
    CombatStarted,
    Cycling,
    DamageDealt,
    Died,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    Reloading,
    RuleFired,
    TimelineEvent,
    UsedUp,
    Waiting,
)
from tg_feature_cards.duels.settings import ReplaySettings, ReplayTexts
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureContext, Stopwatch


@dataclass(frozen=True)
class Step:
    """How the fight is at ``view.time``, and what has happened since the step before."""

    view: FightView
    events: tuple[FightEvent, ...] = ()


@dataclass(frozen=True)
class FightReplay:
    steps: tuple[Step, ...]
    """At least one, at 0."""
    end: float
    """When the result was shown for long enough."""


async def play(ctx: FeatureContext[CardsSettings], replay: FightReplay) -> None:
    """Show it on the overlay, which has to have the stage. Returns when it is over."""
    watch = Stopwatch()
    show = FightShow(ctx, watch, replay.steps[0].view)
    try:
        await show.enter()
        for step in replay.steps[1:]:
            await asyncio.sleep(max(step.view.time - watch.time, 0))
            await show.update(step.view, step.events)
        await asyncio.sleep(max(replay.end - watch.time, 0))
    finally:
        await show.leave()


def replay_of(
    result: CombatResult,
    sides: Sequence[Sequence[Combatant]],
    game: CardsGame,
    replay: ReplaySettings,
    *,
    roles: Mapping[str, tuple[Role, str | None]] | None = None,
) -> FightReplay:
    """``sides``: everyone in the fight, all there from its start. ``roles``: as for
    :func:`describe_fighters`."""
    return _Replay(result, sides, game, replay, roles or {}).build()


@dataclass(frozen=True)
class _Clock:
    """Converts combat time to the overlay's time."""

    start: float
    scale: float

    def at(self, t: float) -> float:
        return round(self.start + t * self.scale, 3)


@dataclass(frozen=True)
class _Shown:
    """A progress, and until when it is shown: it may stop before it is done."""

    progress: Progress
    until: float


def _shown(
    progress: Sequence[Progress], stop: float, clock: _Clock, busy_below: float
) -> list[_Shown]:
    """What an indicator shows of ``progress`` (in combat time). It stops at ``stop`` (the
    fighter's death or the end).

    Two or more in a row that each take less than ``busy_below`` seconds would only flicker; they
    become one busy stretch.
    """

    def fast(seconds: float) -> bool:
        return round(seconds * clock.scale, 6) < busy_below

    groups: list[list[Progress]] = []
    for one in progress:
        if one.since >= stop or one.until <= one.since:
            continue
        last = groups[-1][-1] if groups else None
        if (
            last is not None
            and last.pace == one.pace
            and fast(last.until - last.since)
            and fast(one.until - one.since)
            and fast(one.since - last.until)
        ):
            groups[-1].append(one)
        else:
            groups.append([one])
    return [
        _Shown(
            Progress(
                since=clock.at(group[0].since),
                until=clock.at(group[-1].until),
                pace=group[0].pace,
                busy=len(group) > 1,
            ),
            clock.at(min(group[-1].until, stop)),
        )
        for group in groups
    ]


def _now(shown: Sequence[_Shown], time: float) -> Progress | None:
    index = bisect_right(shown, time, key=lambda one: one.progress.since) - 1
    return shown[index].progress if index >= 0 and time < shown[index].until else None


@dataclass
class _Card:
    card: Card
    view: CardView
    cycles: list[Progress] = field(default_factory=list[Progress])
    reloads: list[Progress] = field(default_factory=list[Progress])
    cycling: list[_Shown] = field(default_factory=list[_Shown])
    reloading: list[_Shown] = field(default_factory=list[_Shown])
    used_up: float | None = None
    burned: float | None = None

    def at(self, time: float) -> CardView:
        return self.view.model_copy(
            update={
                "cycling": _now(self.cycling, time),
                "reloading": _now(self.reloading, time),
                "used_up": self.used_up is not None and self.used_up <= time,
                "burned": self.burned is not None and self.burned <= time,
            }
        )


@dataclass
class _Fighter:
    view: FighterView
    cards: dict[str, _Card]
    health: list[tuple[float, float]]
    """When it changed, and to what."""
    waits: list[Progress] = field(default_factory=list[Progress])
    acts: list[_Shown] = field(default_factory=list[_Shown])
    stop: float = 0
    """Combat time after which nothing gets ready any more: they died, or it was over."""
    died: float | None = None

    def card(self, card_id: str) -> str:
        """The key of a card: of the first copy that isn't gone."""
        keys = [key for key, card in self.cards.items() if card.card.id == card_id]
        return next((key for key in keys if self.cards[key].burned is None), keys[-1])

    def at(self, time: float) -> FighterView:
        index = bisect_right(self.health, time, key=lambda change: change[0]) - 1
        return self.view.model_copy(
            update={
                "health": round(self.health[index][1], 1),
                "alive": self.died is None or time < self.died,
                "acts": _now(self.acts, time),
                "cards": {key: card.at(time) for key, card in self.cards.items()},
            }
        )


def _pace(wait: Waiting, usual: float) -> Pace:
    rate = wait.until - wait.t
    if rate < usual * 0.99:  # a little tolerance for rounding
        return "faster"
    return "slower" if rate > usual * 1.01 else "usual"


class _Replay:
    def __init__(
        self,
        result: CombatResult,
        sides: Sequence[Sequence[Combatant]],
        game: CardsGame,
        replay: ReplaySettings,
        roles: Mapping[str, tuple[Role, str | None]],
    ) -> None:
        self._result = result
        self._settings = replay
        look = game.sprites.look if replay.view == SPRITES_VIEW else replay.look
        self._look = look.model_dump(mode="json")
        self._cards = {
            card.id: card
            for side in sides
            for fighter in side
            for card in (fighter.character, *fighter.action_cards, *fighter.passives)
        }
        self._held = held_images(self._cards.values(), game)
        self._clock = _Clock(replay.intro_ms / 1000, replay.ms_per_second(result.duration) / 1000)
        self._end = self._clock.at(result.duration)
        started = result.timeline[0]
        assert isinstance(started, CombatStarted)  # the engine always starts with it
        most = {info.id: info.max_health for info in started.fighters}
        views = describe_fighters(
            sides,
            {fighter: (health, health) for fighter, health in most.items()},
            image_of={f.character.id: game.image_of(f.character) for side in sides for f in side},
            sprites={f.id: sprite_of(f, game) for side in sides for f in side},
            roles=roles,
        )
        self._fighters = {
            fighter.id: _Fighter(
                view=views[key_of(fighter.id)],
                cards=_cards_of(fighter, game),
                health=[(0, most[fighter.id])],
                stop=result.duration,
            )
            for side in sides
            for fighter in side
        }
        self._events: list[FightEvent] = []

    def build(self) -> FightReplay:
        for event in self._result.timeline:
            self._read(event)
        for fighter in self._fighters.values():
            self._finish(fighter)
        steps = [Step(self._view(0))]
        waiting = list(reversed(self._events))
        for time in self._times():
            events: list[FightEvent] = []
            while waiting and waiting[-1].t <= time:
                events.append(waiting.pop())
            steps.append(Step(self._view(time), tuple(events)))
        return FightReplay(tuple(steps), self._end + self._settings.outro_ms / 1000)

    def _read(self, event: TimelineEvent) -> None:
        """What it changes, and what there is to tell of it."""
        t = self._clock.at(event.t)
        texts = self._settings.texts
        told = describe_event(event, t, self._cards, self._held)
        match event:
            case Waiting():
                usual = (
                    event.base_rate if self._settings.usual_rate == "card" else event.lasting_rate
                )
                wait = Progress(since=event.t, until=event.until, pace=_pace(event, usual))
                self._fighters[event.fighter].waits.append(wait)
            case Cycling():
                cycle = Progress(since=event.t, until=event.until)
                self._action(event.fighter, event.slot).cycles.append(cycle)
            case Reloading():
                reload = Progress(since=event.t, until=event.until)
                self._action(event.fighter, event.slot).reloads.append(reload)
            case UsedUp():
                self._action(event.fighter, event.slot).used_up = t
            case CardBurned():
                fighter = self._fighters[event.fighter]
                fighter.cards[fighter.card(event.card)].burned = t
            case Idled():
                told = FighterChanged(type="idle", t=t, fighter=key_of(event.fighter))
            case RuleFired():
                told = CardWorked(
                    t=t,
                    fighter=key_of(event.fighter),
                    name=effect_name(self._cards[event.card]),
                    card=self._fighters[event.fighter].card(event.card),
                )
            case Attack():
                if event.damage > 0:
                    self._fighters[event.target].health.append((t, event.target_health))
            case DamageDealt() | Healed() | HealthSet() | HealthCapped():
                self._fighters[event.fighter].health.append((t, event.health))
            case Died():
                self._fighters[event.fighter].died = t
                self._fighters[event.fighter].stop = event.t
            case _:
                pass
        if isinstance(event, Attack | ActionUsed) and isinstance(told, AttackHappened | CardUsed):
            told = told.model_copy(update={"card": _action_key(event.slot)})
        if isinstance(told, AttackHappened | HealthChanged) and told.amount > 0:
            told = told.model_copy(update={"text": _number(told, texts)})
        if told is not None:
            self._events.append(told)

    def _action(self, fighter_id: str, slot: int) -> _Card:
        return self._fighters[fighter_id].cards[_action_key(slot)]

    def _finish(self, fighter: _Fighter) -> None:
        """What the indicators show, now that everything about the fighter is known."""
        busy_below = self._settings.busy_below_ms / 1000
        fighter.acts = _shown(fighter.waits, fighter.stop, self._clock, busy_below)
        for card in fighter.cards.values():
            card.cycling = _shown(card.cycles, fighter.stop, self._clock, busy_below)
            card.reloading = _shown(card.reloads, fighter.stop, self._clock, busy_below)

    def _times(self) -> list[float]:
        """When something changes; what is close together only once, at the last of its times."""
        shown = [
            one
            for fighter in self._fighters.values()
            for progress in (
                fighter.acts,
                *(card.cycling for card in fighter.cards.values()),
                *(card.reloading for card in fighter.cards.values()),
            )
            for one in progress
        ]
        times = {self._clock.start, self._end}
        times.update(self._clock.at(event.t) for event in self._result.timeline)
        times.update(one.progress.since for one in shown)
        times.update(one.until for one in shown)
        steps: list[float] = []
        first = -1.0
        for time in sorted(time for time in times if time <= self._end):
            if steps and time - first < self._settings.step_ms / 1000:
                steps[-1] = time
            else:
                steps.append(time)
                first = time
        return steps

    def _view(self, time: float) -> FightView:
        settings = self._settings
        over = time >= self._end
        start = self._clock.start
        starting = time < start
        return FightView(
            view=settings.view,
            phase="over" if over else "start" if starting else "fight",
            outcome=("draw" if self._result.winner is None else "won") if over else None,
            winner=self._result.winner if over else None,
            headline=self._headline() if over else None,
            time=time,
            since=self._end if over else 0 if starting else start,
            until=start if starting else None,
            fighters={key_of(id_): fighter.at(time) for id_, fighter in self._fighters.items()},
            fade_ms=settings.fade_ms,
            look=self._look,
        )

    def _headline(self) -> str:
        texts = self._settings.texts
        winners = [
            f.view.name for f in self._fighters.values() if f.view.side == self._result.winner
        ]
        match winners:
            case []:
                return texts.draw
            case [winner]:
                return texts.win.format(winner=winner)
            case _:
                return texts.win_together.format(winners=", ".join(winners))


def _action_key(slot: int) -> str:
    return f"action:{slot}"


def _cards_of(fighter: Combatant, game: CardsGame) -> dict[str, _Card]:
    def shown(card: Card, place: Literal["character", "action", "passive"]) -> _Card:
        view = CardView(
            name=card.name,
            kind=card.kind,
            place=place,
            weapon_type=card.weapon_type if isinstance(card, WeaponCard) else None,
            image=game.image_of(card),
            color=game.rarities[card.rarity].color,
        )
        return _Card(card, view)

    return {
        **{
            _action_key(slot): shown(card, "action")
            for slot, card in enumerate(fighter.action_cards)
        },
        **{f"passive:{i}": shown(card, "passive") for i, card in enumerate(fighter.passives)},
        "character": shown(fighter.character, "character"),
    }


def _number(event: AttackHappened | HealthChanged, texts: ReplayTexts) -> str:
    if event.type == "heal":
        return texts.heal.format(amount=f"{event.amount:.0f}")
    return texts.hit.format(damage=f"{event.amount:.0f}")
