"""Cards: the collectible things players pull from packs and equip on their character.

Every card has the base attributes (``id``, ``name``, ``rarity``, ``size``, ...) and a
``kind`` that decides its remaining attributes and how combat uses it:

- ``weapon``: attacks foes when ready.
- ``trait``: an effect that activates on its own when its trigger happens.
- ``burn_trait``: like a trait, but used up when it activates (removed from the inventory).
"""

from typing import Annotated, Literal

from pydantic import Field

from tg_feature_cards.domain.base import ID_PATTERN, StrictModel
from tg_feature_cards.domain.traits import TraitRule

type CardKind = Literal["weapon", "trait", "burn_trait"]

CARD_KINDS: tuple[CardKind, ...] = ("weapon", "trait", "burn_trait")


class Rarity(StrictModel):
    name: str = Field(min_length=1)
    """Shown to viewers, e.g. "Epic"."""
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class _CardBase(StrictModel):
    id: str = Field(pattern=ID_PATTERN)
    """Stable key stored in inventories and loadouts. Renaming ``name`` keeps them intact."""
    name: str = Field(min_length=1, max_length=60)
    rarity: str
    """Key of one of the ``rarities``."""
    size: int = Field(default=1, ge=1)
    """How much of a slot group's capacity the card takes up when equipped."""
    weight: float = Field(default=1, gt=0)
    """Relative chance among the cards of the same rarity in a pack."""
    description: str = ""
    """Shown to viewers, e.g. what a trait does."""
    image: str | None = None
    """Image for the overlay, relative to the feature's assets folder. Default per kind."""


class WeaponCard(_CardBase):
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


class TraitCard(_CardBase):
    kind: Literal["trait", "burn_trait"]
    """``burn_trait``: used up when its effect activates."""
    rules: tuple[TraitRule, ...] = ()
    """What the trait does in combat (see :mod:`tg_feature_cards.domain.traits`)."""


type Card = Annotated[WeaponCard | TraitCard, Field(discriminator="kind")]
"""Any card. The ``kind`` field tells Pydantic which model to use."""
