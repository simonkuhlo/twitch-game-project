"""Cards: the collectible things players pull from packs.

Every card has the base attributes (``id``, ``name``, ``rarity``, ``weight``, ...) and a
``kind`` that decides its remaining attributes and how the game uses it:

- ``weapon``: attacks foes when ready.
- ``trait``: an effect that activates on its own when its trigger happens.
- ``burn_trait``: like a trait, but used up when it activates (removed from the inventory).
- ``character``: an archetype a player can play (base stats and slot groups).
- ``boss``: like a character, but nobody can play it: viewers fight it together.

Weapons and traits are **equipable**: they go into a character's slot groups and take up
their ``size`` there. Characters are not equipable: a player owning one can choose it.

Weapons and characters can have a ``passive``: rules like a trait's that come with the card.

Rarities and cards can be restricted (:data:`Availability`): trophies can be owned but not used,
unobtainable cards never reach a player. That only counts for players: bosses, their allies and
the admin tools use every card.
"""

from collections.abc import Mapping
from typing import Annotated, Literal, Self, TypeIs

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import ID_PATTERN, QUALIFIED_ID_PATTERN, StrictModel
from tg_feature_cards.domain.traits import (
    Passive,
    Targeting,
    TraitRule,
    check_weapon_passive,
    refuse_any_weapon,
)

type EquipableKind = Literal["weapon", "trait", "burn_trait"]
type FighterKind = Literal["character", "boss"]
type CardKind = Literal["weapon", "trait", "burn_trait", "character", "boss"]
type Availability = Literal["normal", "trophy", "unobtainable"]
"""What players can do with a card. ``trophy``: own it, but not equip or play it.
``unobtainable``: not even own it."""

EQUIPABLE_KINDS: tuple[EquipableKind, ...] = ("weapon", "trait", "burn_trait")
CARD_KINDS: tuple[CardKind, ...] = (*EQUIPABLE_KINDS, "character", "boss")


class Rarity(StrictModel):
    name: str = Field(min_length=1)
    """Shown to viewers, e.g. "Epic"."""
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    availability: Availability = "normal"
    """What players can do with the cards of this rarity, unless a card says otherwise."""


class _CardBase(StrictModel):
    id: str = Field(pattern=QUALIFIED_ID_PATTERN)
    """Stable key stored in inventories and loadouts. Renaming ``name`` keeps them intact."""
    name: str = Field(min_length=1, max_length=60)
    rarity: str
    """Key of one of the ``rarities``."""
    weight: float = Field(default=1, gt=0)
    """Relative chance among the cards of the same rarity in a pack."""
    availability: Availability | None = None
    """What players can do with the card. ``None``: what its rarity says."""
    description: str = ""
    """Shown to viewers, e.g. what a trait does."""
    image: str | None = None
    """Path of the image inside the collection's folder, e.g. ``images/colt.png``. Default per
    kind."""


class EquipableCard(_CardBase):
    """A card that goes into a character's slot groups: a weapon or a trait."""

    size: int = Field(default=1, ge=1)
    """How much of a slot group's capacity the card takes up when equipped."""


class WeaponCard(EquipableCard):
    kind: Literal["weapon"] = "weapon"
    weapon_type: str
    """One of ``weapon_types``. Other cards' effects can refer to it."""
    action_type: str
    """One of ``action_types``. Other cards' effects can refer to it."""
    damage: float = Field(ge=0)
    """Base damage of a hit."""
    accuracy: float = Field(ge=0, le=100)
    """In percent. Part of the hit chance."""
    cycle_time: float = Field(ge=0)
    """Seconds after a shot before the weapon is ready again."""
    reload_time: float = Field(ge=0)
    """Seconds to reload once the loaded ammo is used up."""
    max_loaded_ammo: int = Field(ge=0)
    """Shots before a reload. 0: never needs reloading (e.g. melee)."""
    crit_multiplier: float = Field(ge=1)
    """Damage multiplier of a critical hit."""
    passive: Passive | None = None
    """Works while the weapon is equipped, and only for this weapon unless its rules say
    otherwise (``any_weapon``)."""

    @model_validator(mode="after")
    def _passive_can_work(self) -> Self:
        if self.passive is not None:
            check_weapon_passive(self.passive, self.weapon_type, self.action_type)
        return self


class TraitCard(EquipableCard):
    kind: Literal["trait", "burn_trait"]
    """``burn_trait``: used up when its effect activates."""
    rules: tuple[TraitRule, ...] = ()
    """What the trait does in combat (see :mod:`tg_feature_cards.domain.traits`)."""

    @model_validator(mode="after")
    def _rules_fit_the_kind(self) -> Self:
        refuse_any_weapon(self.rules)
        if self.kind == "burn_trait" and any(rule.max_fires is not None for rule in self.rules):
            raise ValueError("a burn trait fires only once, so it can't have `max_fires`")
        return self


class BaseStats(StrictModel):
    max_health: float = Field(gt=0)
    accuracy: float = Field(ge=0, le=100)
    """In percent. Part of every weapon's hit chance."""
    crit_chance: float = Field(ge=0, le=100)
    """In percent. Chance that a hit is critical."""
    action_rate: float = Field(gt=0)
    """Seconds the character waits before picking and doing its next action."""
    threat: float = Field(default=1, ge=0)
    """How likely enemies attack this character, compared to the others on its side."""


class SlotGroup(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    """Stable key stored in loadouts."""
    name: str = Field(min_length=1)
    amount: int = Field(ge=1)
    """Capacity: the sizes of the equipped cards add up to at most this."""
    kinds: tuple[EquipableKind, ...] = ()
    """Card kinds allowed here. Empty: any equipable kind."""

    def accepts(self, card: Card) -> bool:
        return is_equipable(card) and (not self.kinds or card.kind in self.kinds)


class Character(_CardBase):
    """A character card: an archetype with base stats and slot groups a player can play. Or a
    boss: the same, but only for boss fights."""

    kind: FighterKind = "character"
    stats: BaseStats
    slots: tuple[SlotGroup, ...] = Field(min_length=1)
    """Slot groups in order. Auto-equip fills the first group that fits."""
    targeting: Targeting = Targeting()
    """Whom the character attacks, unless effects change it."""
    passive: Passive | None = None
    """What the character does in combat by itself, whatever is equipped."""

    @model_validator(mode="after")
    def _passive_can_work(self) -> Self:
        if self.passive is not None:
            refuse_any_weapon(self.passive.rules)
        return self


type Card = Annotated[WeaponCard | TraitCard | Character, Field(discriminator="kind")]
"""Any card. The ``kind`` field tells Pydantic which model to use."""


def availability_of(card: Card, rarities: Mapping[str, Rarity]) -> Availability:
    """What players can do with the card: what it says itself, or else its rarity."""
    if card.availability is not None:
        return card.availability
    rarity = rarities.get(card.rarity)
    return "normal" if rarity is None else rarity.availability


def is_playable(card: Card, rarities: Mapping[str, Rarity]) -> bool:
    """Whether players can play the card as their character."""
    return card.kind == "character" and availability_of(card, rarities) == "normal"


def is_equipable(card: Card) -> TypeIs[WeaponCard | TraitCard]:
    """Whether the card goes into slot groups (a weapon or a trait, not a character). Whether
    players may equip it is another question, see :func:`availability_of`."""
    return isinstance(card, EquipableCard)


def rules_of(card: Card) -> tuple[TraitRule, ...]:
    """What the card does in combat besides its stats: a trait's rules or the passive's."""
    if isinstance(card, TraitCard):
        return card.rules
    return card.passive.rules if card.passive else ()


def effect_name(card: Card) -> str:
    """What to call the card's rules when they fire: the passive's name, or the trait's."""
    if isinstance(card, TraitCard) or card.passive is None:
        return card.name
    return card.passive.name
