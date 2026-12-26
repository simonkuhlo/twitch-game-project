"""What a simulated fight produces: a timeline of typed events and the result.

Every event has ``t``, the combat time in seconds, and ``type``, which tells the events
apart (also in JSON, for the overlay replay). Fighters and cards are named by their
``id``. Events come in the order they happened; events with the same ``t`` happened "at the
same moment" but in this order.
"""

from typing import Annotated, Literal

from pydantic import Field

from tg_feature_cards.domain.base import StrictModel
from tg_feature_cards.domain.traits import Preference, Stat, Trigger


class _Event(StrictModel):
    t: float
    """Seconds of combat time."""


class FighterInfo(StrictModel):
    id: str
    name: str
    """Only for showing; everything else refers to the ``id``."""
    side: int
    """Index of the fighter's side, 0 or 1 in a duel."""
    character: str
    max_health: float
    """After ``combat_start`` effects."""
    weapons: tuple[str, ...]
    """Equipped weapon card ids, in the order they are tried."""
    traits: tuple[str, ...]
    """Equipped trait and burn trait card ids."""


class CombatStarted(_Event):
    type: Literal["combat_started"] = "combat_started"
    fighters: tuple[FighterInfo, ...]
    initiative: tuple[str, ...]
    """Fighter ids in initiative order: who goes first when things happen at the same time."""


class FighterJoined(_Event):
    """A fighter entered the running fight. The effects of their ``combat_start`` rules follow."""

    type: Literal["fighter_joined"] = "fighter_joined"
    fighter: FighterInfo


class Waiting(_Event):
    """A fighter starts waiting for their next action."""

    type: Literal["waiting"] = "waiting"
    fighter: str
    until: float
    """When they act: ``until - t`` is the action rate that counts for this wait."""
    base_rate: float
    """The character card's action rate, to tell whether this wait is unusually long."""
    lasting_rate: float
    """The action rate without temporary effects (modifiers with a duration)."""


class Idled(_Event):
    """A fighter's turn came, but none of their weapons was ready."""

    type: Literal["idled"] = "idled"
    fighter: str


class TraitFired(_Event):
    type: Literal["trait_fired"] = "trait_fired"
    fighter: str
    """The owner of the trait, or of the weapon or character with the passive."""
    card: str
    """The trait card, or the weapon or character card whose passive fired."""
    trigger: Trigger


class ModifierAdded(_Event):
    type: Literal["modifier_added"] = "modifier_added"
    fighter: str
    """Who the modifier applies to."""
    source: str
    """Who caused it (the card's owner)."""
    card: str
    stat: Stat
    add: float
    multiply: float
    weapon_types: tuple[str, ...]
    action_types: tuple[str, ...]
    """With these: only counts for such weapons."""
    only_slot: int | None = None
    """Set: only counts for the fighter's weapon in this slot (a weapon's own passive)."""
    until: float | None
    """When it ends; ``None``: at the end of the fight."""
    stacks: int
    """Stacks of this modifier on the fighter now (1 if it doesn't stack)."""


class ModifierEnded(_Event):
    type: Literal["modifier_ended"] = "modifier_ended"
    fighter: str
    card: str
    stat: Stat
    reason: Literal["expired", "reset"]
    count: int = 1
    """How many modifiers (stacks) ended."""


class Attack(_Event):
    """One use of a weapon: who shot whom with what, and what came of it."""

    type: Literal["attack"] = "attack"
    fighter: str
    target: str
    weapon: str
    slot: int
    """Position of the weapon among the fighter's weapons (0 = first)."""
    hit_chance: float
    """In percent."""
    hit: bool
    crit: bool
    blocked: bool = False
    """It would have hit (critically, with ``crit``), but a trait of the target blocked it."""
    damage: float
    """0 on a miss or when blocked."""
    target_health: float
    """The target's health after the damage, at least 0 (traits may still save them)."""
    ammo: int | None
    """Ammo left in the weapon; ``None``: never needs reloading."""

    @property
    def outcome(self) -> Literal["miss", "blocked", "crit", "hit"]:
        """What to show of it, in one word."""
        if not self.hit:
            return "miss"
        if self.blocked:
            return "blocked"
        return "crit" if self.crit else "hit"


class Cycling(_Event):
    type: Literal["cycling"] = "cycling"
    fighter: str
    weapon: str
    slot: int
    until: float
    """When the weapon is ready again."""


class Reloading(_Event):
    type: Literal["reloading"] = "reloading"
    fighter: str
    weapon: str
    slot: int
    until: float
    """When the reload is done (then the weapon still cycles once)."""


class Reloaded(_Event):
    type: Literal["reloaded"] = "reloaded"
    fighter: str
    weapon: str
    slot: int


class HealthSet(_Event):
    type: Literal["health_set"] = "health_set"
    fighter: str
    card: str
    health: float


class Healed(_Event):
    """A ``heal`` effect. Without one if nobody needed it."""

    type: Literal["healed"] = "healed"
    fighter: str
    """Who was healed."""
    source: str
    """The fighter whose card did it."""
    card: str
    amount: float
    """Health they really got."""
    health: float
    """Their health after it."""


class DamageDealt(_Event):
    """A ``damage`` effect."""

    type: Literal["damage_dealt"] = "damage_dealt"
    fighter: str
    """Who was damaged."""
    source: str
    """The fighter whose card did it."""
    card: str
    damage: float
    health: float
    """Their health after it, at least 0 (traits may still save them)."""


class TargetingSet(_Event):
    """A ``set_targeting`` effect: the fighter now picks their targets differently."""

    type: Literal["targeting_set"] = "targeting_set"
    fighter: str
    card: str
    prefer: Preference
    strength: float
    until: float | None
    """Combat time it ends at; ``None``: end of fight."""


class TargetingEnded(_Event):
    """A ``set_targeting`` effect ran out."""

    type: Literal["targeting_ended"] = "targeting_ended"
    fighter: str
    card: str
    prefer: Preference


class CardBurned(_Event):
    type: Literal["card_burned"] = "card_burned"
    fighter: str
    card: str


class Died(_Event):
    type: Literal["died"] = "died"
    fighter: str


type EndReason = Literal["victory", "no_survivors", "time_limit"]


class CombatEnded(_Event):
    type: Literal["combat_ended"] = "combat_ended"
    winner: int | None
    """Index of the winning side; ``None``: a draw."""
    reason: EndReason


type TimelineEvent = Annotated[
    CombatStarted
    | FighterJoined
    | Waiting
    | Idled
    | TraitFired
    | ModifierAdded
    | ModifierEnded
    | Attack
    | Cycling
    | Reloading
    | Reloaded
    | HealthSet
    | Healed
    | DamageDealt
    | TargetingSet
    | TargetingEnded
    | CardBurned
    | Died
    | CombatEnded,
    Field(discriminator="type"),
]


class CombatResult(StrictModel):
    winner: int | None
    """Index of the winning side; ``None``: a draw."""
    duration: float
    """Seconds of combat time."""
    health: dict[str, float]
    """Fighter id → health at the end."""
    burned: dict[str, tuple[str, ...]]
    """Fighter id → burn trait card ids used up (one entry per copy)."""
    timeline: tuple[TimelineEvent, ...]
