"""The combat engine: simulates a fight, at once or step by step, and gives a timeline (no IO,
no asyncio, no real clock).

- :mod:`.stats`: base values and modifiers.
- :mod:`.engine`: the simulation (character loop, action cards and their states, rules).
- :mod:`.targeting`: which enemy an attack goes to.
- :mod:`.timeline`: the events and the result it produces.

What cards can do is configured with the building blocks in
:mod:`tg_feature_cards.domain.rules`.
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
from tg_feature_cards.domain.combat.targeting import Candidate, target_weights
from tg_feature_cards.domain.combat.timeline import (
    ActionUsed,
    Attack,
    CardBurned,
    CombatEnded,
    CombatResult,
    CombatStarted,
    Cycling,
    DamageDealt,
    Died,
    FighterInfo,
    FighterJoined,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    RuleFired,
    TargetingEnded,
    TargetingSet,
    TimelineEvent,
    UsedUp,
    Waiting,
)

__all__ = [
    "ActionUsed",
    "Attack",
    "Candidate",
    "CardBurned",
    "Combat",
    "CombatEnded",
    "CombatInput",
    "CombatResult",
    "CombatRules",
    "CombatStarted",
    "Combatant",
    "Cycling",
    "DamageDealt",
    "Died",
    "FighterInfo",
    "FighterJoined",
    "Healed",
    "HealthCapped",
    "HealthSet",
    "Idled",
    "Join",
    "Modifier",
    "ModifierAdded",
    "ModifierEnded",
    "Reloaded",
    "Reloading",
    "RuleFired",
    "TargetingEnded",
    "TargetingSet",
    "TimelineEvent",
    "UsedUp",
    "Waiting",
    "base_value",
    "combatant",
    "evaluate",
    "simulate",
    "target_weights",
]
