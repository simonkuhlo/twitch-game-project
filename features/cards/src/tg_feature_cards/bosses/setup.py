"""Who fights in the next boss fight: the boss and the viewers' allies, with their cards.

An admin sets it up on the *Boss fight* page. It is kept in the database, so that the next fight,
also one opened by an action, has the same fighters until somebody changes them.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Annotated

from pydantic import Field, StringConstraints

from tg_feature_cards.domain import Character, Loadout, StrictModel, loadout_problems
from tg_feature_cards.domain.combat import Combatant, combatant
from tg_feature_cards.settings import CardsGame


class BossChoice(StrictModel):
    character: str
    """Id of a boss card."""
    loadout: Loadout = Field(default_factory=dict[str, list[str]])
    """Slot group id → card ids. Nobody needs to own the cards."""


class AllyChoice(StrictModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    character: str
    """Id of a character or boss card."""
    loadout: Loadout = Field(default_factory=dict[str, list[str]])


class BossSetup(StrictModel):
    boss: BossChoice
    allies: tuple[AllyChoice, ...] = ()
    """Fight on the viewers' side, from the start."""


@dataclass(frozen=True, kw_only=True)
class BossFighters:
    """A setup that works, ready to fight."""

    boss: Combatant
    allies: tuple[Combatant, ...]


def setup_problems(game: CardsGame, setup: BossSetup) -> list[str]:
    """Why there can't be a fight with this setup, e.g. because a card is gone; empty if there
    can."""
    found: list[str] = []
    boss = game.fighter_by_id.get(setup.boss.character)
    if boss is None or boss.kind != "boss":
        found.append(f"There is no boss {setup.boss.character!r}.")
    else:
        found += _loadout_problems(game, boss.name, boss, setup.boss.loadout)
    most = game.boss_fight.max_allies
    if len(setup.allies) > most:
        found.append(f"There can be at most {most} allies.")
    for ally in setup.allies:
        character = game.fighter_by_id.get(ally.character)
        if character is None:
            found.append(f"{ally.name}: There is no character {ally.character!r}.")
        else:
            found += _loadout_problems(game, ally.name, character, ally.loadout)
    return found


def _loadout_problems(
    game: CardsGame, name: str, character: Character, loadout: Mapping[str, Sequence[str]]
) -> list[str]:
    problems = loadout_problems(character, loadout, None, game.card_by_id)
    return [f"{name}: {problem}" for problem in problems]


def boss_fighters(game: CardsGame, setup: BossSetup) -> BossFighters:
    """The fighters of a setup without :func:`setup_problems`."""

    def fighter(name: str, character: Character, loadout: Loadout, id: str) -> Combatant:
        return combatant(name, character, loadout, game.card_by_id, id=id)

    boss = game.fighter_by_id[setup.boss.character]
    # The ids can't be viewers' ids, so nobody is mixed up.
    return BossFighters(
        boss=fighter(boss.name, boss, setup.boss.loadout, f"boss:{boss.id}"),
        allies=tuple(
            replace(
                fighter(
                    ally.name, game.fighter_by_id[ally.character], ally.loadout, f"ally:{number}"
                ),
                support=True,
            )
            for number, ally in enumerate(setup.allies, start=1)
        ),
    )
