"""The building blocks of what a card does in combat, as config.

Passive cards and consumables have ``rules``. Each rule says **when** it fires (a
trigger, optionally only for certain weapons) and **what** it does (a list of effects)::

    rules = [
      { on = "hit", effects = [{ type = "modify", stat = "crit_chance", add = 5, stack = "x" }] },
      { on = "miss", effects = [{ type = "reset", stack = "x" }] },
    ]

Action cards (weapons included) and characters use the same rules in their optional ``passive``
(:class:`Passive`), which is never used up. An action card's passive concerns that one card
unless a rule or effect says ``any_weapon``.

An action card that isn't a weapon also has ``effects`` without a rule: they happen when the
character uses it.

New cards only combine these blocks in TOML; a new *kind* of trigger or effect needs code
(here and in :mod:`tg_feature_cards.domain.combat`). Every block is a validated model, so a
typo in a card fails at startup.
"""

from collections.abc import Iterable
from typing import Annotated, Literal, Self, get_args

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import StrictModel

type Stat = Literal[
    # The character's (``stats`` in config):
    "max_health",
    "accuracy",
    "crit_chance",
    "action_rate",
    "threat",
    # Each weapon card's (``weapon_accuracy`` is the card's ``accuracy``); ``cycle_time``: each
    # action card's:
    "damage",
    "weapon_accuracy",
    "crit_multiplier",
    "cycle_time",
    "reload_time",
]
"""A stat modifiers can change. One flat Literal, so the settings form shows a dropdown."""

type Trigger = Literal[
    "combat_start",
    "before_attack",
    "after_attack",
    "hit",
    "miss",
    "crit",
    "incoming_hit",
    "incoming_crit",
    "damage_taken",
    "lethal_damage",
]
"""When a rule fires. All but ``combat_start`` concern one attack and its weapon:

- ``combat_start``: once, before anybody acts.
- ``before_attack`` / ``after_attack``: around each of the owner's own attacks.
- ``hit`` / ``miss`` / ``crit``: the owner's attack hit, missed, or hit critically (``hit``
  fires for critical hits too).
- ``incoming_hit`` / ``incoming_crit``: the owner is about to be hit, normally or critically
  (never both), before any damage. Effects can stop it (``block``).
- ``damage_taken``: the owner was hit, or damaged by a ``damage`` effect, and survived.
- ``lethal_damage``: that would kill the owner. Effects can still save them (``set_health``,
  ``heal``).

What a ``damage_taken`` or ``lethal_damage`` rule causes is a reaction. It can't go on forever:
damage dealt by a reaction fires no ``damage_taken``, and ``lethal_damage`` fires once per
fighter until everything that followed from the first damage is over.
"""

OF_FIGHTER: frozenset[Stat] = frozenset({"max_health", "threat"})
"""The stats that have nothing to do with the card being used."""

OF_ANY_ACTION: frozenset[Stat] = frozenset({"cycle_time", "action_rate"})
"""The stats that count for every action card. All others but :data:`OF_FIGHTER` only count for
attacks, so for weapons."""

OWN_ATTACK_TRIGGERS: frozenset[Trigger] = frozenset(
    {"before_attack", "after_attack", "hit", "miss", "crit"}
)
"""The triggers about the owner's own attacks (with one of the owner's weapons)."""

BLOCKABLE_TRIGGERS: frozenset[Trigger] = frozenset({"incoming_hit", "incoming_crit"})
"""The triggers before a hit lands, which an effect can still stop."""

REACTION_TRIGGERS: frozenset[Trigger] = frozenset({"damage_taken", "lethal_damage"})
"""The triggers about damage the owner took."""

type Target = Literal["self", "allies", "enemies", "all"]
"""Who an effect applies to: the card's owner, every other living fighter of their side, every
living enemy, or every living fighter."""

STATS: tuple[Stat, ...] = get_args(Stat.__value__)
TRIGGERS: tuple[Trigger, ...] = get_args(Trigger.__value__)
TARGETS: tuple[Target, ...] = get_args(Target.__value__)

type Preference = Literal["none", "lowest_health", "highest_health", "last_target", "most_damage"]
"""Which enemies a fighter prefers to attack:

- ``none``: nobody in particular.
- ``lowest_health`` / ``highest_health``: who has the least or most of their max health left.
- ``last_target``: whom they attacked last.
- ``most_damage``: who has dealt them the most damage.

What each one does is in :mod:`tg_feature_cards.domain.combat.targeting`.
"""

PREFERENCES: tuple[Preference, ...] = get_args(Preference.__value__)


class Targeting(StrictModel):
    """How a fighter picks whom to attack: a random living enemy, weighted by ``threat``."""

    prefer: Preference = "none"
    """The threat of these enemies is multiplied by ``strength``."""
    strength: float = Field(default=5, ge=1)
    """How much more likely a preferred enemy is attacked. 1: no more than the others."""


class WeaponFilter(StrictModel):
    """Restricts something to certain weapons. Both lists empty: any weapon, or none."""

    weapon_types: tuple[str, ...] = ()
    """Only weapons with one of these ``weapon_type`` values. Empty: any type."""
    fire_modes: tuple[str, ...] = ()
    """Only weapons with one of these ``fire_mode`` values. Empty: any type."""

    @property
    def filters_weapons(self) -> bool:
        return bool(self.weapon_types or self.fire_modes)

    def matches(self, weapon_type: str | None, fire_mode: str | None) -> bool:
        """Whether a weapon passes; ``None`` stands for "no weapon involved"."""
        if not self.filters_weapons:
            return True
        if weapon_type is None or fire_mode is None:
            return False
        return (not self.weapon_types or weapon_type in self.weapon_types) and (
            not self.fire_modes or fire_mode in self.fire_modes
        )


class ModifyEffect(WeaponFilter):
    """Changes a stat: ``(base + all adds) * all multiplies``, for a while or for the fight.

    With ``weapon_types`` / ``fire_modes``, the modifier only counts while the stat is
    used for such a weapon (an attack with it, or the wait after that attack).
    """

    type: Literal["modify"] = "modify"
    stat: Stat
    add: float = 0
    """Added to the base value (before multiplying). Percent points for percent stats."""
    multiply: float = Field(default=1, ge=0)
    """The value is multiplied by this, e.g. ``0.8`` = 20 % less."""
    duration: float | None = Field(default=None, gt=0)
    """Seconds of combat time. Omitted: until the fight ends."""
    target: Target = "self"
    stack: str | None = None
    """Name of a stack: modifiers with the same name on the same fighter count as stacks of
    one effect, limited by ``max_stacks`` and removed together by a ``reset`` effect."""
    max_stacks: int = Field(default=1, ge=1)
    """With ``stack``: at most this many at once; one more replaces the oldest."""
    any_weapon: bool = False
    """Only in an action card's passive: the modifier isn't limited to that card. Needed to
    change ``max_health``, ``threat`` or other fighters."""

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if self.add == 0 and self.multiply == 1:
            raise ValueError("a modify effect needs `add` or `multiply`")
        if self.stat == "threat" and self.filters_weapons:
            raise ValueError("`threat` involves no weapon, so it can't filter weapons")
        return self


class ResetEffect(StrictModel):
    """Removes all stacks of a stacking modifier (see ``ModifyEffect.stack``). In an
    action card's passive: the stacks this card added."""

    type: Literal["reset"] = "reset"
    stack: str
    target: Target = "self"


class SetHealthEffect(StrictModel):
    """Sets the owner's health, e.g. to 1 on ``lethal_damage`` to survive a killing blow."""

    type: Literal["set_health"] = "set_health"
    health: float = Field(gt=0)
    """At most the owner's max health."""


class HealEffect(StrictModel):
    """Gives health back, up to the max health. It doesn't bring back the dead."""

    type: Literal["heal"] = "heal"
    amount: float = Field(gt=0)
    target: Target = "self"


class DamageEffect(StrictModel):
    """Takes health without an attack: it always hits, never critically, and can't be blocked."""

    type: Literal["damage"] = "damage"
    amount: float = Field(gt=0)
    target: Target = "self"


class BlockEffect(StrictModel):
    """Stops the hit that fired an ``incoming_hit`` / ``incoming_crit`` rule: no damage, and
    no further rules of either fighter react to it as a hit."""

    type: Literal["block"] = "block"


class SetTargetingEffect(Targeting):
    """Changes how the owner picks whom to attack. The newest one counts; when it runs out,
    the one before it does again, and in the end the character's own ``targeting``."""

    type: Literal["set_targeting"] = "set_targeting"
    duration: float | None = Field(default=None, gt=0)
    """Seconds of combat time. Omitted: until the fight ends."""


type Effect = Annotated[
    ModifyEffect
    | ResetEffect
    | SetHealthEffect
    | HealEffect
    | DamageEffect
    | BlockEffect
    | SetTargetingEffect,
    Field(discriminator="type"),
]


class Rule(WeaponFilter):
    """One "when → do" of a card. A consumable is used up the first time any rule fires.

    ``weapon_types`` / ``fire_modes`` limit the rule to attacks with such weapons: the
    owner's own weapon, or for the triggers about being attacked (``incoming_hit``,
    ``incoming_crit``, ``damage_taken``, ``lethal_damage``) the attacker's.
    """

    on: Trigger
    health_below: float | None = Field(default=None, gt=0, le=100)
    """Only with ``damage_taken``: fires only while the owner's health is below this percentage
    of their max health."""
    max_fires: int | None = Field(default=None, ge=1)
    """Fires at most this often per fight, counted per equipped copy. Omitted: no limit. Not
    for consumables, which fire only once anyway."""
    any_weapon: bool = False
    """Only in an action card's passive, for the triggers about the owner's own attacks: fires for
    attacks with any of the owner's weapons, not just this one. Needed if the card is no weapon."""
    effects: tuple[Effect, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _filter_fits_trigger(self) -> Self:
        if self.on == "combat_start" and self.filters_weapons:
            raise ValueError("`combat_start` involves no weapon, so it can't filter weapons")
        if self.health_below is not None and self.on != "damage_taken":
            raise ValueError("`health_below` only works with `damage_taken`")
        if self.on not in BLOCKABLE_TRIGGERS and any(
            isinstance(effect, BlockEffect) for effect in self.effects
        ):
            raise ValueError("`block` only works with `incoming_hit` or `incoming_crit`")
        if self.on == "combat_start" and any(
            isinstance(effect, HealEffect | DamageEffect) for effect in self.effects
        ):
            raise ValueError(
                "`heal` and `damage` don't work with `combat_start`: everybody starts with "
                "full health"
            )
        return self


class Passive(StrictModel):
    """What an action card or character does in combat by itself. Never used up."""

    name: str = Field(min_length=1, max_length=60)
    """Shown on the card, and in the duel replay when it fires."""
    description: str = ""
    """Shown to viewers: what it does."""
    rules: tuple[Rule, ...] = Field(min_length=1)
    """When it fires and what it does, like the rules of a passive card."""


def refuse_any_weapon(rules: Iterable[Rule]) -> None:
    """``any_weapon`` widens an action card's passive; everywhere else it would do nothing."""
    for rule in rules:
        if rule.any_weapon or any(
            isinstance(effect, ModifyEffect) and effect.any_weapon for effect in rule.effects
        ):
            raise ValueError("`any_weapon` only works in the passive of an action card")


def check_action_passive(passive: Passive, weapon: tuple[str, str] | None) -> None:
    """Raises ``ValueError`` for rules and effects that could never do anything on this card.
    ``weapon``: its weapon type and fire mode; ``None``: it is no weapon."""
    weapon_type, fire_mode = weapon or (None, None)
    for rule in passive.rules:
        own_attack = rule.on in OWN_ATTACK_TRIGGERS
        if rule.any_weapon and not own_attack:
            raise ValueError(f"`any_weapon` on a rule doesn't work with `{rule.on}`")
        if own_attack and not rule.any_weapon and weapon is None:
            raise ValueError(
                f"only weapons attack, so a `{rule.on}` rule never fires for this card "
                "(`any_weapon = true` makes it react to all your weapons)"
            )
        if own_attack and not rule.any_weapon and not rule.matches(weapon_type, fire_mode):
            raise ValueError(
                f"a `{rule.on}` rule filters out its own weapon, so it never fires "
                "(`any_weapon = true` makes it react to all your weapons)"
            )
        for effect in rule.effects:
            if not isinstance(effect, ModifyEffect) or effect.any_weapon:
                continue
            if effect.stat in OF_FIGHTER or effect.target != "self":
                raise ValueError(
                    "an action card's passive changes only that card; `max_health`, `threat` "
                    "and other targets need `any_weapon = true` on the effect"
                )
            if weapon is None and effect.stat not in OF_ANY_ACTION:
                raise ValueError(
                    f"`{effect.stat}` only counts for weapons, and this card is none "
                    "(`any_weapon = true` applies it to your weapons)"
                )
            if not effect.matches(weapon_type, fire_mode):
                raise ValueError(
                    "a modify effect filters out its own weapon, so it never counts "
                    "(`any_weapon = true` applies it to all matching weapons)"
                )
