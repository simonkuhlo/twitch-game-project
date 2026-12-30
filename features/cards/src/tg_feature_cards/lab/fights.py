"""The fights to look at: simulated ones from ``fights.toml``, and one that shows every attack."""

import logging
import random
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

from pydantic import Field

from tg_feature_cards.combat_overlay.description import Role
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


type Kind = Literal["duel", "boss_fight"]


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
    sides: Sequence[Sequence[Combatant]]
    kind: Kind = "duel"
    captions: Sequence[Caption] = ()

    @property
    def roles(self) -> dict[str, tuple[Role, str | None]]:
        """In a boss fight, everybody on the second side is a boss."""
        if self.kind == "duel":
            return {}
        return {fighter.id: ("boss", None) for fighter in self.sides[1]}


class FightSpec(StrictModel):
    name: str
    seed: int
    kind: Kind = "duel"
    """Which settings it is shown with."""
    boss_health: int | None = Field(default=None, gt=0)
    """In a boss fight: replaces the max health of the second side's characters."""
    sides: tuple[tuple[str, ...], tuple[str, ...]]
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
        if spec.boss_health is not None:
            sides[1] = [_with_health(boss, spec.boss_health) for boss in sides[1]]
        result = simulate(sides, game.combat, rng)
        fights.append(Fight(spec.name, result, sides, spec.kind))
    return fights


def _fighter(text: str, game: CardsGame, rng: random.Random) -> Combatant:
    name, _, spec = (part.strip() for part in text.partition("="))
    if spec == RANDOM:
        character_id, loadout = random_loadout(game, rng)
        return build_fighter(game, character_id, loadout, name)
    return parse_fighter(spec, name, game)


def _with_health(fighter: Combatant, health: int) -> Combatant:
    stats = fighter.character.stats.model_copy(update={"max_health": health})
    character = fighter.character.model_copy(update={"stats": stats})
    return replace(fighter, character=character)


GAP = 1.5
"""Seconds between two attacks of the showcase."""


def showcase(game: CardsGame) -> Fight:
    """Not a real fight: a miss, a block, a hit and a critical hit in turn, as shots and as
    melee attacks (if the cards have such weapons)."""
    weapons = [card for card in game.cards if isinstance(card, WeaponCard)]
    blade = next((w for w in weapons if w.weapon_type == "melee"), None)
    gun = next((w for w in weapons if w.weapon_type != "melee"), None)
    characters = game.characters
    left = Combatant(name="Alice", character=characters[0], action_cards=(blade,) if blade else ())
    right = Combatant(name="Bob", character=characters[-1], action_cards=(gun,) if gun else ())
    started = simulate([[left], [right]], game.combat, random.Random(0)).timeline[0]
    assert isinstance(started, CombatStarted)
    max_health = {fighter.id: fighter.max_health for fighter in started.fighters}

    events: list[TimelineEvent] = []
    captions: list[Caption] = []
    acted = {left.id: 0.0, right.id: 0.0}  # when each last did something

    def act(fighter_id: str, t: float) -> None:
        since = acted[fighter_id]
        rate = t - since
        events.append(
            Waiting(t=since, fighter=fighter_id, until=t, base_rate=rate, lasting_rate=rate)
        )
        acted[fighter_id] = t

    t = GAP
    for attacker, target, weapon, kind in (
        (right, left, gun, "Shot"),
        (left, right, blade, "Melee"),
    ):
        if weapon is None:
            continue
        health = max_health[target.id]
        for outcome, share in (("miss", 0), ("blocked", 0), ("hit", 0.35), ("critical hit", 0.6)):
            # The other one has nothing ready, and finds out between the attacks.
            act(target.id, t - GAP / 2)
            events.append(Idled(t=t - GAP / 2, fighter=target.id))
            act(attacker.id, t)
            damage = share * max_health[target.id]
            health -= damage
            events.append(
                Attack(
                    t=t,
                    fighter=attacker.id,
                    target=target.id,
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
            until = t + 0.8 * GAP
            if kind == "Shot" and outcome == "blocked":
                events.append(
                    Reloading(t=t, fighter=attacker.id, weapon=weapon.id, slot=0, until=until)
                )
            else:
                events.append(
                    Cycling(t=t, fighter=attacker.id, card=weapon.id, slot=0, until=until)
                )
            captions.append(Caption(t - 0.2, t + GAP - 0.3, f"{kind}: {outcome}"))
            t += GAP
    for fighter_id in (left.id, right.id):
        act(fighter_id, acted[fighter_id] + GAP)
    result = CombatResult(
        winner=None,
        duration=t,
        health=max_health,
        burned={},
        timeline=(started, *sorted(events, key=lambda event: event.t)),
    )
    return Fight("Every attack", result, [[left], [right]], captions=captions)
