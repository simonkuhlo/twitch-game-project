"""Stats and modifiers: how a base value from config becomes the value used in combat.

A stat's value is ``(base + sum of adds) * product of multiplies``, using every modifier
of that stat the fighter has right now, then kept within its limits (percentages 0-100,
times and damage not negative, max health at least 1). Modifiers with a weapon filter only
count when the stat is used for a matching weapon, and modifiers with ``only_slot`` (from an
action card's own passive) only for the card in that slot.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from math import prod

from tg_feature_cards.domain.cards import ActionCard, BaseStats, WeaponCard
from tg_feature_cards.domain.rules import Stat, WeaponFilter

PERCENT_STATS: frozenset[Stat] = frozenset({"accuracy", "crit_chance", "weapon_accuracy"})


@dataclass(eq=False, kw_only=True)
class Modifier:
    """A modifier on one fighter. Compared by identity: two equal modifiers can coexist."""

    stat: Stat
    add: float = 0
    multiply: float = 1
    only: WeaponFilter = field(default_factory=WeaponFilter)
    """The weapons it counts for. Empty: always."""
    only_slot: int | None = None
    """Counts only for the fighter's action card in this slot. ``None``: for all."""
    card: str = ""
    """The card that caused it."""
    stack: str | None = None
    stack_source: tuple[str, int] | None = None
    """The action card copy (fighter id, slot) whose passive added it. Each copy has stacks of
    its own; all others (``None``) are shared by name."""
    until: float | None = None
    """Combat time it ends at; ``None``: end of fight."""


def base_value(stat: Stat, stats: BaseStats, card: ActionCard | None) -> float:
    """The value from config. ``card``: the one being used. What it doesn't have is 0."""
    match stat:
        case "max_health":
            return stats.max_health
        case "accuracy":
            return stats.accuracy
        case "crit_chance":
            return stats.crit_chance
        case "action_rate":
            return stats.action_rate
        case "threat":
            return stats.threat
        case "cycle_time":
            return card.cycle_time if card else 0
        case _ if not isinstance(card, WeaponCard):
            return 0
        case "damage":
            return card.damage
        case "weapon_accuracy":
            return card.accuracy
        case "crit_multiplier":
            return card.crit_multiplier
        case "reload_time":
            return card.reload_time


def evaluate(
    stat: Stat,
    base: float,
    modifiers: Iterable[Modifier],
    card: ActionCard | None,
    slot: int | None = None,
) -> float:
    """``(base + adds) * multiplies`` of the modifiers that apply, within the stat's limits.
    ``slot``: which of the fighter's action cards ``card`` is."""
    weapon = card if isinstance(card, WeaponCard) else None
    weapon_type = weapon.weapon_type if weapon else None
    fire_mode = weapon.fire_mode if weapon else None
    applying = [
        modifier
        for modifier in modifiers
        if modifier.stat == stat
        and modifier.only.matches(weapon_type, fire_mode)
        and modifier.only_slot in (None, slot)
    ]
    value = (base + sum(m.add for m in applying)) * prod(m.multiply for m in applying)
    if stat in PERCENT_STATS:
        return min(max(value, 0.0), 100.0)
    if stat == "max_health":
        return max(value, 1.0)
    return max(value, 0.0)
