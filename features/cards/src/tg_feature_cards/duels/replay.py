"""Turns a fight's timeline into the data of the ``duel`` cue.

Overlay templates can't run scripts, so the replay is pure CSS: every change (a health bar
state, a damage number, a weapon getting ready) is an element with its own ``at_ms``, which
the template uses as an ``animation-delay``. This module only says *what* happens *when*,
in real time: combat time after the replay speed in ``[settings.duels.replay]``. Where
things are and what they look like is up to the template, which the combat lab makes
(:mod:`tg_feature_cards.lab`).
"""

from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from tg_feature_cards.domain import Card, StrictModel, WeaponCard, effect_name, known_placeholders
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
    FighterInfo,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    Reloading,
    RuleFired,
    UsedUp,
    Waiting,
)

DATA_VERSION = 2
"""Version of the ``duel`` cue's data. Raise it when something is renamed, removed or means
something else: looks exported from the combat lab before then need a new export."""


class ReplayTexts(StrictModel):
    """Texts shown in the replay. ``{placeholders}`` are filled in."""

    hit: str = "-{damage}"
    """The number over a fighter who takes damage."""
    heal: str = "+{amount}"
    """The number over a fighter who is healed."""
    win: str = "{winner} wins!"
    win_together: str = "{winners} win!"
    """If the winning side has several fighters."""
    draw: str = "Draw!"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.hit.format(damage=1)
            self.heal.format(amount=1)
            self.win.format(winner="w")
            self.win_together.format(winners="w, w")
            self.draw.format()
        return self


class ReplaySettings(StrictModel):
    """How the overlay replays a duel. What it looks like is up to the template, see
    :mod:`tg_feature_cards.lab`."""

    speed: float = Field(default=1, gt=0)
    """Combat seconds per real second: 1 = real time, 2 = twice as fast."""
    max_seconds: float | None = Field(default=None, gt=0)
    """If set, longer fights are sped up so the fight part takes at most this long."""
    intro_ms: int = Field(default=1500, ge=0)
    """Shown before the fight starts."""
    outro_ms: int = Field(default=4000, ge=0)
    """Shown after the fight (the winner)."""
    usual_rate: Literal["card", "lasting"] = "card"
    """An action rate counts as fast or slow (green or red) if it is faster or slower than
    usual. Usual is what the character ``card`` says, or the ``lasting`` rate: with cards,
    but without temporary effects."""
    busy_below_ms: int = Field(default=500, ge=0)
    """Progress that starts over again and again faster than this stays full and shimmers
    instead of flickering. In real time, so after the replay speed. 0: never."""
    card_ms: int = Field(default=800, ge=100)
    """How long a flashing card is shown."""
    texts: ReplayTexts = ReplayTexts()

    def ms_per_second(self, combat_seconds: float) -> float:
        """Real milliseconds per second of combat for a fight of this length."""
        scale = 1000 / self.speed
        if self.max_seconds is not None and combat_seconds * scale > self.max_seconds * 1000:
            scale = self.max_seconds * 1000 / combat_seconds
        return scale


type Pace = Literal["usual", "faster", "slower"]


@dataclass(frozen=True)
class _Refill:
    """A progress indicator running from ``start`` to ``until`` (combat time)."""

    start: float
    until: float
    pace: Pace = "usual"


@dataclass(frozen=True)
class _Clock:
    """Converts combat time to the replay's real time."""

    intro_ms: int
    scale: float

    def at(self, t: float) -> int:
        return self.intro_ms + round(t * self.scale)

    def lasting(self, seconds: float) -> int:
        return round(seconds * self.scale)


@dataclass(frozen=True)
class _Progress:
    shown: list[JsonValue]
    busy: list[tuple[float, float]]
    """When the indicator is constantly refilling: other effects stay calm meanwhile."""

    def is_busy(self, t: float) -> bool:
        return any(start < t < stop for start, stop in self.busy)

    def starts_in_busy(self, t: float) -> bool:
        """Like :meth:`is_busy`, but for what starts the refill itself (using a weapon)."""
        return any(start <= t < stop for start, stop in self.busy)


def _progress(
    refills: Sequence[_Refill], stop: float, clock: _Clock, busy_below_ms: int
) -> _Progress:
    """The states of one indicator. It stops at ``stop`` (the fighter's death or the end).

    Two or more refills in a row that each take less than ``busy_below_ms`` would only
    flicker; they become one busy stretch.
    """

    def fast(seconds: float) -> bool:
        return round(seconds * clock.scale, 3) < busy_below_ms

    groups: list[list[_Refill]] = []
    for refill in refills:
        if refill.start >= stop or refill.until <= refill.start:
            continue
        last = groups[-1][-1] if groups else None
        if (
            last is not None
            and last.pace == refill.pace
            and fast(last.until - last.start)
            and fast(refill.until - refill.start)
            and fast(refill.start - last.until)
        ):
            groups[-1].append(refill)
        else:
            groups.append([refill])

    shown: list[JsonValue] = []
    busy: list[tuple[float, float]] = []
    for group in groups:
        start, until = group[0].start, group[-1].until
        end = min(until, stop)
        if len(group) > 1:
            busy.append((start, end))
        shown.append(
            {
                "at_ms": clock.at(start),
                "dur_ms": clock.lasting(end - start),
                "fill": 1 if len(group) > 1 else round((end - start) / (until - start), 3),
                "pace": group[0].pace,
                "busy": len(group) > 1,
            }
        )
    return _Progress(shown, busy)


def _pace(wait: Waiting, usual_rate: Literal["card", "lasting"]) -> Pace:
    usual = wait.base_rate if usual_rate == "card" else wait.lasting_rate
    rate = wait.until - wait.t
    if rate < usual * 0.99:  # a little tolerance for rounding
        return "faster"
    return "slower" if rate > usual * 1.01 else "usual"


def _fighter_data(
    info: FighterInfo,
    fighter: Combatant,
    result: CombatResult,
    replay: ReplaySettings,
    clock: _Clock,
    face: Callable[[Card], dict[str, JsonValue]],
    *,
    offset: float,
) -> dict[str, JsonValue]:
    """Everything the template shows of one fighter."""
    cards = {
        card.id: card for card in (fighter.character, *fighter.action_cards, *fighter.passives)
    }
    died_at = next(
        (e.t for e in result.timeline if isinstance(e, Died) and e.fighter == info.id), None
    )
    stop = result.duration if died_at is None else died_at

    def moments(times: Sequence[float]) -> list[JsonValue]:
        return [{"at_ms": clock.at(t)} for t in times]

    health: list[JsonValue] = []
    numbers: list[JsonValue] = []
    effects: list[JsonValue] = []
    flashes: list[JsonValue] = []
    waits: list[_Refill] = []
    actions: list[tuple[float, str]] = []
    cycles: dict[int, list[_Refill]] = {}
    reloads: dict[int, list[_Refill]] = {}
    uses: dict[int, list[float]] = {}
    used_up: dict[int, float] = {}
    fired: dict[str, list[float]] = {}
    burned: dict[str, list[float]] = {}
    lanes: list[int] = []  # until when each place for a flashing rule is taken

    def set_health(t: float, value: float) -> None:
        pct = 100 * value / info.max_health if info.max_health else 0
        health.append({"at_ms": clock.at(t), "pct": round(pct, 1), "value": round(value)})

    def number(t: float, text: str, *, crit: bool = False, heal: bool = False) -> None:
        numbers.append({"at_ms": clock.at(t), "text": text, "crit": crit, "heal": heal})

    def flash(card: Card, t: float, label: str, lane: int) -> None:
        flashes.append({**face(card), "at_ms": clock.at(t), "label": label, "lane": lane})

    def free_lane(at_ms: int) -> int:
        lane = next((i for i, until in enumerate(lanes) if until <= at_ms), len(lanes))
        lanes[lane : lane + 1] = [at_ms + replay.card_ms]
        return lane + 1  # 0 is the action cards' place

    for event in result.timeline:
        match event:
            case Attack() if event.target == info.id:
                if event.blocked:
                    effects.append({"at_ms": clock.at(event.t), "effect": "blocked"})
                if event.damage > 0:
                    set_health(event.t, event.target_health)
                    text = replay.texts.hit.format(damage=f"{event.damage:.0f}")
                    number(event.t, text, crit=event.crit)
            case DamageDealt() if event.fighter == info.id:
                set_health(event.t, event.health)
                number(event.t, replay.texts.hit.format(damage=f"{event.damage:.0f}"))
            case Healed() if event.fighter == info.id:
                set_health(event.t, event.health)
                number(event.t, replay.texts.heal.format(amount=f"{event.amount:.0f}"), heal=True)
            case Attack() if event.fighter == info.id:
                actions.append((event.t, "attack"))
                uses.setdefault(event.slot, []).append(event.t)
                weapon = cards[event.weapon]
                flash(weapon, event.t, weapon.name, 0)
            case ActionUsed() if event.fighter == info.id:
                actions.append((event.t, "use"))
                uses.setdefault(event.slot, []).append(event.t)
                flash(cards[event.card], event.t, cards[event.card].name, 0)
            case UsedUp() if event.fighter == info.id:
                used_up[event.slot] = event.t
            case Idled() if event.fighter == info.id:
                actions.append((event.t, "idle"))
            case Waiting() if event.fighter == info.id:
                waits.append(_Refill(event.t, event.until, _pace(event, replay.usual_rate)))
            case Cycling() if event.fighter == info.id:
                cycles.setdefault(event.slot, []).append(_Refill(event.t, event.until))
            case Reloading() if event.fighter == info.id:
                reloads.setdefault(event.slot, []).append(_Refill(event.t, event.until))
            case RuleFired() if event.fighter == info.id:
                fired.setdefault(event.card, []).append(event.t)
                card = cards[event.card]
                flash(card, event.t, effect_name(card), free_lane(clock.at(event.t)))
            case CardBurned() if event.fighter == info.id:
                burned.setdefault(event.card, []).append(event.t)
            case HealthCapped() if event.fighter == info.id:
                set_health(event.t, event.health)
            case HealthSet() if event.fighter == info.id:
                set_health(event.t, event.health)
                effects.append({"at_ms": clock.at(event.t), "effect": "saved"})
            case _:
                pass

    action = _progress(waits, stop, clock, replay.busy_below_ms)
    action_cards: list[JsonValue] = []
    for slot, card in enumerate(fighter.action_cards):
        cycling = _progress(cycles.get(slot, []), stop, clock, replay.busy_below_ms)
        reloading = _progress(reloads.get(slot, []), stop, clock, replay.busy_below_ms)
        used = [t for t in uses.get(slot, []) if not cycling.starts_in_busy(t)]
        action_cards.append(
            {
                **face(card),
                "cycling": cycling.shown,
                "reloading": reloading.shown,
                "uses": moments(used),
                "used_up": moments([used_up[slot]] if slot in used_up else []),
            }
        )
    passives: list[JsonValue] = []
    copies: Counter[str] = Counter()
    for card in fighter.passives:
        # Each copy of a consumable is used up on its own, one after another.
        copy = copies[card.id]
        copies[card.id] += 1
        passives.append(
            {
                **face(card),
                "uses": moments(fired.get(card.id, [])),
                "burned": moments(burned.get(card.id, [])[copy : copy + 1]),
            }
        )
    return {
        "name": info.name,
        "side": info.side,
        "offset": offset,
        "character": fighter.character.name,
        "image": face(fighter.character)["image"],
        "max_health": round(info.max_health),
        "won": result.winner == info.side,
        "died": died_at is not None,
        "died_ms": clock.at(stop),
        "health": health,
        "numbers": numbers,
        "effects": effects,
        "waits": action.shown,
        "actions": [
            {"at_ms": clock.at(t), "action": what} for t, what in actions if not action.is_busy(t)
        ],
        "action_cards": action_cards,
        "passives": passives,
        "flashes": flashes,
    }


def replay_data(
    result: CombatResult,
    fighters: Sequence[Combatant],
    *,
    replay: ReplaySettings,
    image_of: Callable[[Card], str],
    color_of: Callable[[Card], str],
) -> tuple[dict[str, JsonValue], int]:
    """The ``duel`` cue's data and its duration in milliseconds.

    ``fighters`` are everyone in the fight, all there from its start;
    ``image_of`` gives a card's image path below the assets folder, ``color_of`` its color.
    """
    clock = _Clock(replay.intro_ms, replay.ms_per_second(result.duration))
    started = result.timeline[0]
    assert isinstance(started, CombatStarted)  # the engine always starts with it
    combatants = {fighter.id: fighter for fighter in fighters}
    cards = {
        card.id: card for f in fighters for card in (f.character, *f.action_cards, *f.passives)
    }

    # Where a fighter stands in their side's column, counted from its middle: 0 alone,
    # -0.5 and 0.5 for two.
    per_side = Counter(info.side for info in started.fighters)
    offsets: dict[str, float] = {}
    placed: Counter[int] = Counter()
    for info in started.fighters:
        offsets[info.id] = placed[info.side] - (per_side[info.side] - 1) / 2
        placed[info.side] += 1
    sides = {info.id: info.side for info in started.fighters}

    def face(card: Card) -> dict[str, JsonValue]:
        return {
            "name": card.name,
            "kind": card.kind,
            "image": image_of(card),
            "color": color_of(card),
        }

    shown: list[JsonValue] = [
        _fighter_data(
            info, combatants[info.id], result, replay, clock, face, offset=offsets[info.id]
        )
        for info in started.fighters
    ]

    attacks: list[JsonValue] = []
    for event in result.timeline:
        if not isinstance(event, Attack):
            continue
        weapon = cards[event.weapon]
        attacks.append(
            {
                "at_ms": clock.at(event.t),
                "outcome": event.outcome,
                "fighter_image": image_of(combatants[event.fighter].character),
                "weapon_image": image_of(weapon),
                "weapon_type": weapon.weapon_type if isinstance(weapon, WeaponCard) else "",
                "side": sides[event.fighter],
                "offset": offsets[event.fighter],
                "target_offset": offsets[event.target],
            }
        )

    combat_ms = clock.lasting(result.duration)
    end_ms = replay.intro_ms + combat_ms
    winners = [info.name for info in started.fighters if info.side == result.winner]
    texts = replay.texts
    match winners:
        case []:
            outcome = texts.draw
        case [winner]:
            outcome = texts.win.format(winner=winner)
        case _:
            outcome = texts.win_together.format(winners=", ".join(winners))
    data: dict[str, JsonValue] = {
        "fighters": shown,
        "attacks": attacks,
        "rows": max(per_side.values()),
        "intro_ms": replay.intro_ms,
        "combat_ms": combat_ms,
        "end_ms": end_ms,
        "outro_ms": replay.outro_ms,
        "result": outcome,
        "card_ms": replay.card_ms,
    }
    return data, end_ms + replay.outro_ms
