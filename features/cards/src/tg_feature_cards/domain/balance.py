"""Balancing: simulate many duels between loadouts and count who wins.

Pure (no IO): used by the admin area's *Balancing* page and by ``tgame-duel``.

Every pair of contenders fights ``runs`` times. Sides alternate (the first contender is
side 0 in even runs, side 1 in odd ones), so a side advantage in the engine can't skew
the result. Run ``n`` uses the seed ``seed + n``: the same input gives the same report.
"""

import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from tg_feature_cards.domain.cards import Character, is_equipable
from tg_feature_cards.domain.catalog import Catalog
from tg_feature_cards.domain.characters import Loadout, auto_equip, loadout_problems
from tg_feature_cards.domain.combat import Combatant, CombatRules, combatant, simulate


@dataclass(frozen=True)
class Contender:
    """A loadout to test: a character and the cards it carries."""

    name: str
    character: str
    """Character id."""
    loadout: Mapping[str, Sequence[str]]
    """Slot group id → card ids, in slot order."""


def equip(catalog: Catalog, character_id: str, card_ids: Sequence[str]) -> Loadout:
    """Put the cards into the character's slot groups (first group with room that accepts
    the kind). Raises ``ValueError`` for unknown ids or cards that don't fit."""
    character = _character(catalog, character_id)
    if unknown := [card_id for card_id in card_ids if card_id not in catalog.card_by_id]:
        raise ValueError(f"unknown cards: {', '.join(unknown)}")
    cards = [catalog.card_by_id[card_id] for card_id in card_ids]
    loadout: Loadout = {}
    added = auto_equip(character, loadout, Counter(card_ids), cards, catalog.card_by_id)
    if len(added) < len(cards):
        left = Counter(card_ids) - Counter(card_id for _, card_id in added)
        raise ValueError(f"{character.name} has no room for: {', '.join(left.elements())}")
    return loadout


def build_fighter(
    catalog: Catalog, character_id: str, loadout: Mapping[str, Sequence[str]], name: str
) -> Combatant:
    """The fighter of a character with this loadout, whoever owns the cards. Raises
    ``ValueError`` with every reason if the character or the loadout isn't possible."""
    character = _character(catalog, character_id)
    if problems := loadout_problems(character, loadout, None, catalog.card_by_id):
        raise ValueError(" ".join(problems))
    return combatant(name, character, loadout, catalog.card_by_id)


def _character(catalog: Catalog, character_id: str) -> Character:
    character = catalog.fighter_by_id.get(character_id)
    if character is None:
        raise ValueError(
            f"no character {character_id!r}; known: {', '.join(catalog.fighter_by_id)}"
        )
    return character


def random_loadout(catalog: Catalog, rng: random.Random) -> tuple[str, Loadout]:
    """A random character id and a loadout for it: at least one card, up to as many as fit,
    no card twice, and a weapon among them if the character can carry one. Only what players
    can play and equip, since a boss wouldn't be a match for anybody.
    """
    usable = catalog.usable_by_id
    character = rng.choice([c for c in catalog.characters if c.id in usable])
    cards = [card for card in usable.values() if is_equipable(card)]
    rng.shuffle(cards)
    first_weapon = next(
        (
            card
            for card in cards
            if card.kind == "weapon"
            and any(g.accepts(card) and card.size <= g.amount for g in character.slots)
        ),
        None,
    )
    if first_weapon is not None:
        cards.remove(first_weapon)
        cards.insert(0, first_weapon)
    owned = Counter(card.id for card in cards)
    fitting = auto_equip(character, {}, owned, cards, catalog.card_by_id)
    loadout: Loadout = {group.id: [] for group in character.slots}
    for group_id, card_id in fitting[: rng.randint(1, len(fitting))] if fitting else ():
        loadout[group_id].append(card_id)
    return character.id, loadout


@dataclass(frozen=True)
class Matchup:
    """How one contender did against another."""

    wins: int
    losses: int
    draws: int
    average_duration: float
    """Seconds of combat time."""

    @property
    def runs(self) -> int:
        return self.wins + self.losses + self.draws

    def flipped(self) -> Matchup:
        return Matchup(self.losses, self.wins, self.draws, self.average_duration)


@dataclass(frozen=True)
class BalanceReport:
    names: tuple[str, ...]
    runs: int
    """Duels per pair."""
    seed: int
    matchups: tuple[tuple[Matchup | None, ...], ...]
    """``matchups[i][j]``: contender ``i`` against ``j``; ``None`` on the diagonal."""

    def overall(self, index: int) -> Matchup:
        """Contender ``index`` against everyone else, added up."""
        cells = [cell for cell in self.matchups[index] if cell is not None]
        runs = sum(cell.runs for cell in cells)
        duration = sum(cell.average_duration * cell.runs for cell in cells)
        return Matchup(
            wins=sum(cell.wins for cell in cells),
            losses=sum(cell.losses for cell in cells),
            draws=sum(cell.draws for cell in cells),
            average_duration=duration / runs if runs else 0.0,
        )


def duel_many(
    first: Combatant, second: Combatant, rules: CombatRules, runs: int, seed: int
) -> Matchup:
    """``runs`` duels, alternating sides; counted from ``first``'s point of view."""
    wins = losses = draws = 0
    duration = 0.0
    for run in range(runs):
        flip = run % 2 == 1
        sides = [[second], [first]] if flip else [[first], [second]]
        result = simulate(sides, rules, random.Random(seed + run))
        duration += result.duration
        if result.winner is None:
            draws += 1
        elif (result.winner == 0) != flip:
            wins += 1
        else:
            losses += 1
    return Matchup(wins, losses, draws, duration / runs if runs else 0.0)


def balance(
    catalog: Catalog,
    rules: CombatRules,
    contenders: Sequence[Contender],
    *,
    runs: int,
    seed: int,
) -> BalanceReport:
    """Every pair of contenders fights ``runs`` times. Raises ``ValueError`` for a contender
    whose loadout can't be built (the message names it)."""
    if len(contenders) < 2:
        raise ValueError("needs at least two contenders")
    if runs < 1:
        raise ValueError("runs must be at least 1")
    names = [c.name for c in contenders]
    if len(set(names)) < len(names):
        raise ValueError("contender names must be unique")
    # The engine needs distinct fighters in a fight: "A" against "B".
    pairs: list[tuple[Combatant, Combatant]] = []
    for contender in contenders:
        try:
            pairs.append(
                (
                    build_fighter(catalog, contender.character, contender.loadout, "A"),
                    build_fighter(catalog, contender.character, contender.loadout, "B"),
                )
            )
        except ValueError as error:
            raise ValueError(f"{contender.name}: {error}") from None
    size = len(contenders)
    grid: list[list[Matchup | None]] = [[None] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1, size):
            matchup = duel_many(pairs[i][0], pairs[j][1], rules, runs, seed)
            grid[i][j] = matchup
            grid[j][i] = matchup.flipped()
    return BalanceReport(
        names=tuple(names),
        runs=runs,
        seed=seed,
        matchups=tuple(tuple(row) for row in grid),
    )
