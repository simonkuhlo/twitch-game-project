"""The combat engine: simulates a fight instantly and returns a timeline (no IO, no asyncio).

- :mod:`.stats`: base values and modifiers.
- :mod:`.engine`: the simulation (character loop, *Use weapon*, weapon states, traits).
- :mod:`.timeline`: the events and the result it produces.

What traits can do is configured with the building blocks in
:mod:`tg_feature_cards.domain.traits`.
"""

from tg_feature_cards.domain.combat.engine import Combatant, CombatRules, combatant, simulate
from tg_feature_cards.domain.combat.stats import Modifier, base_value, evaluate
from tg_feature_cards.domain.combat.timeline import (
    Attack,
    CardBurned,
    CombatEnded,
    CombatResult,
    CombatStarted,
    Died,
    FighterInfo,
    HealthSet,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    TimelineEvent,
    TraitFired,
)

__all__ = [
    "Attack",
    "CardBurned",
    "CombatEnded",
    "CombatResult",
    "CombatRules",
    "CombatStarted",
    "Combatant",
    "Died",
    "FighterInfo",
    "HealthSet",
    "Modifier",
    "ModifierAdded",
    "ModifierEnded",
    "Reloaded",
    "Reloading",
    "TimelineEvent",
    "TraitFired",
    "base_value",
    "combatant",
    "evaluate",
    "simulate",
]
