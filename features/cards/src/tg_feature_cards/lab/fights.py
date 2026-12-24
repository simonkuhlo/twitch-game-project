"""The fights to look at: simulated ones from ``fights.toml``, and one that shows every attack."""

import logging
import random
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tg_feature_cards.domain import StrictModel, WeaponCard
from tg_feature_cards.domain.balance import build_fighter, random_loadout
from tg_feature_cards.domain.combat import (
    Attack,
    Combatant,
    CombatResult,
    CombatStarted,
    Cycling,
    Idled,
    Reloading,
    TimelineEvent,
    Waiting,
    simulate,
)
from tg_feature_cards.settings import CardsGame
from tg_feature_cards.simulate import parse_fighter

logger = logging.getLogger(__name__)

FIGHTS = Path(__file__).parent / "fights.toml"
RANDOM = "random"
"""In place of a fighter's character and cards. No id: those have the collection in front."""


@dataclass(frozen=True)
class Caption:
    """A text the lab shows for a while (combat time)."""

    start: float
    until: float
    text: str


@dataclass(frozen=True)
class Fight:
    name: str
    result: CombatResult
    fighters: Sequence[Combatant]
    captions: Sequence[Caption] = ()


class FightSpec(StrictModel):
    name: str
    seed: int
    sides: tuple[tuple[str, ...], ...]
    """Fighters per side, each ``<name> = <character>:<card>,<card>,...`` or
    ``<name> = random``."""


class _Fights(StrictModel):
    fights: tuple[FightSpec, ...] = ()


def load_fights(game: CardsGame, path: Path = FIGHTS) -> list[Fight]:
    """The fights whose cards exist in the enabled collections, and the showcase."""
    specs = _Fights.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    fights = [showcase(game)]
    for spec in specs.fights:
        rng = random.Random(spec.seed)
        try:
            sides = [[_fighter(text, game, rng) for text in side] for side in spec.sides]
        except ValueError as error:
            logger.warning("Left out the fight %r: %s", spec.name, error)
            continue
        result = simulate(sides, game.combat, rng)
        fights.append(Fight(spec.name, result, [f for side in sides for f in side]))
    return fights


def _fighter(text: str, game: CardsGame, rng: random.Random) -> Combatant:
    name, _, spec = (part.strip() for part in text.partition("="))
    if spec == RANDOM:
        character_id, loadout = random_loadout(game, rng)
        return build_fighter(game, character_id, loadout, name)
    return parse_fighter(spec, name, game)


GAP = 1.5
"""Seconds between two attacks of the showcase."""


def showcase(game: CardsGame) -> Fight:
    """Not a real fight: a miss, a block, a hit and a critical hit in turn, as shots and as
    melee attacks (if the cards have such weapons)."""
    weapons = [card for card in game.cards if isinstance(card, WeaponCard)]
    blade = next((w for w in weapons if w.weapon_type == "melee"), None)
    gun = next((w for w in weapons if w.weapon_type != "melee"), None)
    characters = game.characters
    left = Combatant(name="Alice", character=characters[0], weapons=(blade,) if blade else ())
    right = Combatant(name="Bob", character=characters[-1], weapons=(gun,) if gun else ())
    started = simulate([[left], [right]], game.combat, random.Random(0)).timeline[0]
    assert isinstance(started, CombatStarted)
    max_health = {fighter.name: fighter.max_health for fighter in started.fighters}

    events: list[TimelineEvent] = []
    captions: list[Caption] = []
    acted = {left.name: 0.0, right.name: 0.0}  # when each last did something

    def act(name: str, t: float) -> None:
        since = acted[name]
        rate = t - since
        events.append(Waiting(t=since, fighter=name, until=t, base_rate=rate, lasting_rate=rate))
        acted[name] = t

    t = GAP
    for attacker, target, weapon, kind in (
        (right, left, gun, "Shot"),
        (left, right, blade, "Melee"),
    ):
        if weapon is None:
            continue
        health = max_health[target.name]
        for outcome, share in (("miss", 0), ("blocked", 0), ("hit", 0.35), ("critical hit", 0.6)):
            # The other one has nothing ready, and finds out between the attacks.
            act(target.name, t - GAP / 2)
            events.append(Idled(t=t - GAP / 2, fighter=target.name))
            act(attacker.name, t)
            damage = share * max_health[target.name]
            health -= damage
            events.append(
                Attack(
                    t=t,
                    fighter=attacker.name,
                    target=target.name,
                    weapon=weapon.id,
                    slot=0,
                    hit_chance=50,
                    hit=outcome != "miss",
                    crit=outcome == "critical hit",
                    blocked=outcome == "blocked",
                    damage=damage,
                    target_health=health,
                    ammo=None,
                )
            )
            # Cycles after every attack; shots also show a reload once.
            progress = Reloading if kind == "Shot" and outcome == "blocked" else Cycling
            events.append(
                progress(t=t, fighter=attacker.name, weapon=weapon.id, slot=0, until=t + 0.8 * GAP)
            )
            captions.append(Caption(t - 0.2, t + GAP - 0.3, f"{kind}: {outcome}"))
            t += GAP
    for name in (left.name, right.name):
        act(name, acted[name] + GAP)
    result = CombatResult(
        winner=None,
        duration=t,
        health=max_health,
        burned={},
        timeline=(started, *sorted(events, key=lambda event: event.t)),
    )
    return Fight("Every attack", result, [left, right], captions)
