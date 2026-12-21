"""The building blocks of traits: what a trait card does in combat, as config.

A trait card has ``rules``. Each rule says **when** it fires (a trigger, optionally only for
certain weapons) and **what** it does (a list of effects)::

    rules = [
      { on = "hit", effects = [{ type = "modify", stat = "crit_chance", add = 5, stack = "x" }] },
      { on = "miss", effects = [{ type = "reset", stack = "x" }] },
    ]

New cards only combine these blocks in TOML; a new *kind* of trigger or effect needs code
(here and in :mod:`tg_feature_cards.domain.combat`). Every block is a validated model, so a
typo in a card fails at startup.
"""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import StrictModel

type Stat = Literal[
    # The character's (``stats`` in config):
    "max_health",
    "accuracy",
    "crit_chance",
    "action_rate",
    # Each weapon card's (``weapon_accuracy`` is the card's ``accuracy``):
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
- ``damage_taken``: the owner was hit and survived.
- ``lethal_damage``: a hit would kill the owner. Effects can still save them (``set_health``).
"""

type Target = Literal["self", "enemies", "all"]
"""Who an effect applies to: the trait's owner, every living enemy, or every living fighter."""


class WeaponFilter(StrictModel):
    """Restricts something to certain weapons. Both lists empty: any weapon, or none."""

    weapon_types: tuple[str, ...] = ()
    """Only weapons with one of these ``weapon_type`` values. Empty: any type."""
    action_types: tuple[str, ...] = ()
    """Only weapons with one of these ``action_type`` values. Empty: any type."""

    @property
    def filters_weapons(self) -> bool:
        return bool(self.weapon_types or self.action_types)

    def matches(self, weapon_type: str | None, action_type: str | None) -> bool:
        """Whether a weapon passes; ``None`` stands for "no weapon involved"."""
        if not self.filters_weapons:
            return True
        if weapon_type is None or action_type is None:
            return False
        return (not self.weapon_types or weapon_type in self.weapon_types) and (
            not self.action_types or action_type in self.action_types
        )


class ModifyEffect(WeaponFilter):
    """Changes a stat: ``(base + all adds) * all multiplies``, for a while or for the fight.

    With ``weapon_types`` / ``action_types``, the modifier only counts while the stat is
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

    @model_validator(mode="after")
    def _changes_something(self) -> Self:
        if self.add == 0 and self.multiply == 1:
            raise ValueError("a modify effect needs `add` or `multiply`")
        return self


class ResetEffect(StrictModel):
    """Removes all stacks of a stacking modifier (see ``ModifyEffect.stack``)."""

    type: Literal["reset"] = "reset"
    stack: str
    target: Target = "self"


class SetHealthEffect(StrictModel):
    """Sets the owner's health, e.g. to 1 on ``lethal_damage`` to survive a killing blow."""

    type: Literal["set_health"] = "set_health"
    health: float = Field(gt=0)
    """At most the owner's max health."""


class BlockEffect(StrictModel):
    """Stops the hit that fired an ``incoming_hit`` / ``incoming_crit`` rule: no damage, and
    no further rules of either fighter react to it as a hit."""

    type: Literal["block"] = "block"


type Effect = Annotated[
    ModifyEffect | ResetEffect | SetHealthEffect | BlockEffect, Field(discriminator="type")
]


class TraitRule(WeaponFilter):
    """One "when → do" of a trait. A burn trait is used up the first time any rule fires.

    ``weapon_types`` / ``action_types`` limit the rule to attacks with such weapons: the
    owner's own weapon, or for the triggers about being attacked (``incoming_hit``,
    ``incoming_crit``, ``damage_taken``, ``lethal_damage``) the attacker's.
    """

    on: Trigger
    health_below: float | None = Field(default=None, gt=0, le=100)
    """Only with ``damage_taken``: fires only while the owner's health is below this percentage
    of their max health."""
    effects: tuple[Effect, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _filter_fits_trigger(self) -> Self:
        if self.on == "combat_start" and self.filters_weapons:
            raise ValueError("`combat_start` involves no weapon, so it can't filter weapons")
        if self.health_below is not None and self.on != "damage_taken":
            raise ValueError("`health_below` only works with `damage_taken`")
        if self.on not in ("incoming_hit", "incoming_crit") and any(
            isinstance(effect, BlockEffect) for effect in self.effects
        ):
            raise ValueError("`block` only works with `incoming_hit` or `incoming_crit`")
        return self
