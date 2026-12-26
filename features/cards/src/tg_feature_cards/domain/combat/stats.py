"""Stats and modifiers: how a base value from config becomes the value used in combat.

A stat's value is ``(base + sum of adds) * product of multiplies``, using every modifier
of that stat the fighter has right now, then kept within its limits (percentages 0-100,
times and damage not negative, max health at least 1). Modifiers with a weapon filter only
count when the stat is used for a matching weapon, and modifiers with ``only_slot`` (from a
weapon's own passive) only for the weapon in that slot.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from math import prod

from tg_feature_cards.domain.cards import BaseStats, WeaponCard
from tg_feature_cards.domain.traits import Stat, WeaponFilter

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
    """Counts only for the fighter's weapon in this slot. ``None``: for all."""
    card: str = ""
    """The card that caused it."""
    stack: str | None = None
    stack_source: tuple[str, int] | None = None
    """The weapon copy (fighter name, slot) whose passive added it. Each copy has stacks of its
    own; those of traits and characters (``None``) are shared by name."""
    until: float | None = None
    """Combat time it ends at; ``None``: end of fight."""


def base_value(stat: Stat, stats: BaseStats, weapon: WeaponCard | None) -> float:
    """The value from config. Weapon stats need a weapon (0 without one)."""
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
        case _ if weapon is None:
            return 0
        case "damage":
            return weapon.damage
        case "weapon_accuracy":
            return weapon.accuracy
        case "crit_multiplier":
            return weapon.crit_multiplier
        case "cycle_time":
            return weapon.cycle_time
        case "reload_time":
            return weapon.reload_time


def evaluate(
    stat: Stat,
    base: float,
    modifiers: Iterable[Modifier],
    weapon: WeaponCard | None,
    slot: int | None = None,
) -> float:
    """``(base + adds) * multiplies`` of the modifiers that apply, within the stat's limits.
    ``slot``: which of the fighter's weapons ``weapon`` is."""
    weapon_type = weapon.weapon_type if weapon else None
    action_type = weapon.action_type if weapon else None
    applying = [
        modifier
        for modifier in modifiers
        if modifier.stat == stat
        and modifier.only.matches(weapon_type, action_type)
        and modifier.only_slot in (None, slot)
    ]
    value = (base + sum(m.add for m in applying)) * prod(m.multiply for m in applying)
    if stat in PERCENT_STATS:
        return min(max(value, 0.0), 100.0)
    if stat == "max_health":
        return max(value, 1.0)
    return max(value, 0.0)
