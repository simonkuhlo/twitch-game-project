"""Cards: the collectible things players pull from packs.

Every card has the base attributes (``id``, ``name``, ``rarity``, ``weight``, ...) and a
``kind`` that decides its remaining attributes and how the game uses it:

- ``action``: has effects when the character uses it.
- ``weapon``: also an action card, but attacks a foe.
- ``passive``: an effect that activates on its own when its trigger happens.
- ``consumable``: like a passive card, but used up when it activates (removed from the inventory).
- ``character``: an archetype a player can play (base stats and slot groups).
- ``boss``: like a character, but nobody can play it: viewers fight it together.

All but characters and bosses are **equipable**: they go into a character's slot groups and take
up their ``size`` there. A player owning a character can choose it instead.

Action cards (weapons too), characters and bosses can have a ``passive``: rules like those of a
passive card, but they come with the card.

Rarities and cards can be restricted (:data:`Availability`): trophies can be owned but not used,
unobtainable cards never reach a player. That only counts for players: bosses, their allies and
the admin tools use every card.
"""

from collections.abc import Callable, Mapping
from typing import Annotated, Literal, Self, TypeIs

from pydantic import Field, model_validator

from tg_feature_cards.domain.base import ID_PATTERN, QUALIFIED_ID_PATTERN, StrictModel
from tg_feature_cards.domain.rules import (
    BlockEffect,
    Effect,
    ModifyEffect,
    Passive,
    Rule,
    Targeting,
    check_action_passive,
    refuse_any_weapon,
)

type EquipableKind = Literal["weapon", "action", "passive", "consumable"]
type FighterKind = Literal["character", "boss"]
type CardKind = Literal["weapon", "action", "passive", "consumable", "character", "boss"]
type Availability = Literal["normal", "trophy", "unobtainable"]
"""What players can do with a card. ``trophy``: own it, but not equip or play it.
``unobtainable``: not even own it."""

EQUIPABLE_KINDS: tuple[EquipableKind, ...] = ("weapon", "action", "passive", "consumable")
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
    """Shown to viewers, e.g. what a passive does."""
    image: str | None = None
    """Path of the image inside the collection's folder, e.g. ``images/colt.png``. Default per
    kind."""


class EquipableCard(_CardBase):
    """A card that goes into a character's slot groups: all but characters and bosses."""

    size: int = Field(default=1, ge=1)
    """How much of a slot group's capacity the card takes up when equipped."""


class ActionCard(EquipableCard):
    """What a character acts with. On its turn, it uses the first one in slot order that is
    ready. What using it does is up to the subclass: attack (:class:`WeaponCard`) or have
    effects (:class:`AbilityCard`)."""

    cycle_time: float = Field(ge=0)
    """Seconds after a use before the card is ready again."""
    initial_cooldown: float = Field(default=0, ge=0)
    """Seconds after its owner entered the fight before the card is ready for the first time."""
    health_below: float | None = Field(default=None, gt=0, le=100)
    """Only ready while its owner's health is below this percentage of their max health."""
    max_uses: int | None = Field(default=None, ge=1)
    """Can be used this often per fight, counted per equipped copy. Omitted: no limit."""
    held_image: str | None = None
    """Path like ``image``: what a fighter shown as a sprite holds in their hands when they use
    it, pointing to the right. Default per kind."""
    passive: Passive | None = None
    """Works while the card is equipped, ready or not, and only for this card unless its rules
    say otherwise (``any_weapon``)."""


class AbilityCard(ActionCard):
    """An action card that is no weapon."""

    kind: Literal["action"]
    effects: tuple[Effect, ...] = Field(min_length=1)
    """What happens when it is used."""

    @model_validator(mode="after")
    def _effects_can_work(self) -> Self:
        if any(isinstance(effect, BlockEffect) for effect in self.effects):
            raise ValueError("`block` stops a hit, so it only works in a rule")
        if any(isinstance(effect, ModifyEffect) and effect.any_weapon for effect in self.effects):
            raise ValueError("`any_weapon` only works in the passive of an action card")
        if self.passive is not None:
            check_action_passive(self.passive, None)
        return self


class WeaponCard(ActionCard):
    kind: Literal["weapon"] = "weapon"
    weapon_type: str
    """One of ``weapon_types``. Other cards' effects can refer to it."""
    fire_mode: str
    """One of ``fire_modes``. Other cards' effects can refer to it."""
    damage: float = Field(ge=0)
    """Base damage of a hit."""
    accuracy: float = Field(ge=0, le=100)
    """In percent. Part of the hit chance."""
    reload_time: float = Field(ge=0)
    """Seconds to reload once the loaded ammo is used up."""
    max_loaded_ammo: int = Field(ge=0)
    """Shots before a reload. 0: never needs reloading (e.g. melee)."""
    crit_multiplier: float = Field(ge=1)
    """Damage multiplier of a critical hit."""

    @model_validator(mode="after")
    def _passive_can_work(self) -> Self:
        if self.passive is not None:
            check_action_passive(self.passive, (self.weapon_type, self.fire_mode))
        return self


class RuleCard(EquipableCard):
    kind: Literal["passive", "consumable"]
    """``consumable``: used up when its effect activates."""
    rules: tuple[Rule, ...] = ()
    """What the card does in combat (see :mod:`tg_feature_cards.domain.rules`)."""

    @model_validator(mode="after")
    def _rules_fit_the_kind(self) -> Self:
        refuse_any_weapon(self.rules)
        if self.kind == "consumable" and any(rule.max_fires is not None for rule in self.rules):
            raise ValueError("a consumable fires only once, so it can't have `max_fires`")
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


class Sprite(StrictModel):
    """The parts a fighter is drawn with where fighters are sprites, each the path of an image
    like ``image``. They are still pictures: the overlay moves them."""

    head: str | None = None
    """Head and body in one, about as wide as high, looking to the right. Omitted: the card's
    image in a circle."""
    hand: str | None = None
    """One hand; it is shown twice. Omitted: a standard one."""
    hat: str | None = None
    """Worn on the head. Omitted: none."""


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
    sprite: Sprite = Sprite()
    """What it looks like as a sprite."""

    @model_validator(mode="after")
    def _passive_can_work(self) -> Self:
        if self.passive is not None:
            refuse_any_weapon(self.passive.rules)
        return self


type Card = Annotated[WeaponCard | AbilityCard | RuleCard | Character, Field(discriminator="kind")]
"""Any card. The ``kind`` field tells Pydantic which model to use."""


def map_images[C: Card](card: C, change: Callable[[str | None], str | None]) -> C:
    """The card with ``change`` applied to every image it can have, ``None`` for those it
    hasn't."""
    update: dict[str, object] = {"image": change(card.image)}
    if isinstance(card, ActionCard):
        update["held_image"] = change(card.held_image)
    if isinstance(card, Character):
        parts = {part: change(getattr(card.sprite, part)) for part in Sprite.model_fields}
        update["sprite"] = card.sprite.model_copy(update=parts)
    return card.model_copy(update=update)


def images_of(card: Card) -> list[str]:
    """The paths of all images the card names."""
    found: list[str] = []

    def note(path: str | None) -> str | None:
        if path is not None:
            found.append(path)
        return path

    map_images(card, note)
    return found


def availability_of(card: Card, rarities: Mapping[str, Rarity]) -> Availability:
    """What players can do with the card: what it says itself, or else its rarity."""
    if card.availability is not None:
        return card.availability
    rarity = rarities.get(card.rarity)
    return "normal" if rarity is None else rarity.availability


def is_playable(card: Card, rarities: Mapping[str, Rarity]) -> bool:
    """Whether players can play the card as their character."""
    return card.kind == "character" and availability_of(card, rarities) == "normal"


def is_equipable(card: Card) -> TypeIs[WeaponCard | AbilityCard | RuleCard]:
    """Whether the card goes into slot groups (not a character or boss). Whether
    players may equip it is another question, see :func:`availability_of`."""
    return isinstance(card, EquipableCard)


def rules_of(card: Card) -> tuple[Rule, ...]:
    """What the card does in combat by itself: its rules or those of its ``passive``."""
    if isinstance(card, RuleCard):
        return card.rules
    return card.passive.rules if card.passive else ()


def effect_name(card: Card) -> str:
    """What to call the card's rules when they fire: the name of its ``passive``, or its own."""
    if isinstance(card, RuleCard) or card.passive is None:
        return card.name
    return card.passive.name
