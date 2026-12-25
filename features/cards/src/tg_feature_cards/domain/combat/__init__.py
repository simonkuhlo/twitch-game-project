"""The combat engine: simulates a fight, at once or step by step, and gives a timeline (no IO,
no asyncio, no real clock).

- :mod:`.stats`: base values and modifiers.
- :mod:`.engine`: the simulation (character loop, *Use weapon*, weapon states, traits).
- :mod:`.timeline`: the events and the result it produces.

What traits can do is configured with the building blocks in
:mod:`tg_feature_cards.domain.traits`.
"""

from tg_feature_cards.domain.combat.engine import (
    Combat,
    Combatant,
    CombatInput,
    CombatRules,
    Join,
    combatant,
    simulate,
)
from tg_feature_cards.domain.combat.stats import Modifier, base_value, evaluate
from tg_feature_cards.domain.combat.timeline import (
    Attack,
    CardBurned,
    CombatEnded,
    CombatResult,
    CombatStarted,
    Cycling,
    Died,
    FighterInfo,
    FighterJoined,
    HealthSet,
    Idled,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    TimelineEvent,
    TraitFired,
    Waiting,
)

__all__ = [
    "Attack",
    "CardBurned",
    "Combat",
    "CombatEnded",
    "CombatInput",
    "CombatResult",
    "CombatRules",
    "CombatStarted",
    "Combatant",
    "Cycling",
    "Died",
    "FighterInfo",
    "FighterJoined",
    "HealthSet",
    "Idled",
    "Join",
    "Modifier",
    "ModifierAdded",
    "ModifierEnded",
    "Reloaded",
    "Reloading",
    "TimelineEvent",
    "TraitFired",
    "Waiting",
    "base_value",
    "combatant",
    "evaluate",
    "simulate",
]
