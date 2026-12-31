"""Fighters as sprites: the pictures they are made of, and how the ``sprites`` view shows them."""

from collections.abc import Iterable
from typing import Protocol

from pydantic import Field

from tg_feature_cards.combat_overlay.description import SpriteView
from tg_feature_cards.domain import AbilityCard, Card, StrictModel, WeaponCard
from tg_feature_cards.domain.combat import Combatant

SPRITES_VIEW = "sprites"
"""The view that gets :class:`SpriteLook` as its own settings."""


class SpriteLook(StrictModel):
    """What the ``sprites`` view looks like. Sizes are pixels of a 1920 x 1080 screen."""

    fighter_size: int = Field(default=110, ge=20, le=400)
    """How big a fighter is at most. With many of them they get smaller, to have room."""
    boss_size: int = Field(default=300, ge=20, le=600)
    ground_height: int = Field(default=300, ge=50, le=1000)
    """How much of the screen, from the bottom, the fighters walk on."""
    wander: float = Field(default=1, ge=0, le=2)
    """How far they stroll from their place. 0: they stand still."""
    aim_ms: int = Field(default=350, ge=0, le=2000)
    """How long somebody takes aim before a shot. The overlay's ``buffer_ms`` limits it."""


class SpriteSettings(StrictModel):
    """Pictures (relative to the assets folder) for fighters and cards without their own. What
    is held points to the right."""

    hand: str = "images/sprites/hand.svg"
    """For characters without their own hands."""
    weapon: str = "images/sprites/rifle.svg"
    """For weapons without their own ``held_image``, unless their type has one."""
    weapon_types: dict[str, str] = Field(
        default_factory=lambda: {
            "revolver": "images/sprites/pistol.svg",
            "pistol": "images/sprites/pistol.svg",
            "arrow": "images/sprites/bow.svg",
            "melee": "images/sprites/blade.svg",
        }
    )
    """Weapon type → picture."""
    look: SpriteLook = SpriteLook()


class Pictures(Protocol):
    """What knows the pictures of cards: the settings."""

    @property
    def sprites(self) -> SpriteSettings: ...

    def image_of(self, card: Card, /) -> str: ...


def held_image(card: WeaponCard | AbilityCard, pictures: Pictures) -> str:
    """What a fighter has in their hands when they use the card."""
    if card.held_image is not None:
        return card.held_image
    if isinstance(card, WeaponCard):
        sprites = pictures.sprites
        return sprites.weapon_types.get(card.weapon_type, sprites.weapon)
    return pictures.image_of(card)


def held_images(cards: Iterable[Card], pictures: Pictures) -> dict[str, str]:
    """Id → :func:`held_image` of all action cards among ``cards``."""
    return {
        card.id: held_image(card, pictures)
        for card in cards
        if isinstance(card, WeaponCard | AbilityCard)
    }


def sprite_of(fighter: Combatant, pictures: Pictures) -> SpriteView:
    parts = fighter.character.sprite
    first = next(iter(fighter.action_cards), None)
    return SpriteView(
        head=parts.head,
        hand=parts.hand or pictures.sprites.hand,
        hat=parts.hat,
        held=None if first is None else held_image(first, pictures),
    )
