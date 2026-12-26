"""What the admin tools can choose from: characters, cards and packs of the enabled collections.
The models several tools use are here too."""

from fastapi import APIRouter
from pydantic import BaseModel, Field

from tg_feature_cards.domain import Loadout, is_equipable
from tg_feature_cards.domain.cards import FighterKind
from tg_feature_cards.player_api import (
    CardInfo,
    RarityInfo,
    SlotInfo,
    card_info,
    slot_infos,
)
from tg_feature_cards.settings import CardsGame


class AdminPack(BaseModel):
    id: str
    name: str


class ContenderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    character: str
    loadout: Loadout
    """Slot group id → card ids. Nobody needs to own the cards."""


class CatalogCharacter(BaseModel):
    id: str
    name: str
    kind: FighterKind
    slots: list[SlotInfo]


class CatalogCard(BaseModel):
    id: str
    name: str
    kind_name: str
    rarity: str
    color: str
    size: int


class CatalogSummary(BaseModel):
    characters: list[CatalogCharacter]
    """Whoever can fight: characters first, then bosses."""
    rarities: list[RarityInfo]
    """From most common to rarest."""
    cards: list[CardInfo]
    """The equipable cards, rarest first."""
    all_cards: list[CatalogCard]
    """Every card, for overlay previews."""
    packs: list[AdminPack]
    """Packs that can be rolled for an overlay preview."""
    default_runs: int
    max_duels: int
    max_per_side: int
    """Fighters on one side of a simulated duel."""


def add_catalog_routes(router: APIRouter, settings: CardsGame) -> None:
    @router.get("/catalog")
    async def catalog() -> CatalogSummary:  # pyright: ignore[reportUnusedFunction]
        return CatalogSummary(
            characters=[
                CatalogCharacter(
                    id=c.id,
                    name=c.name,
                    kind=c.kind,
                    slots=slot_infos(c),
                )
                for c in settings.fighters
            ],
            rarities=[
                RarityInfo(key=key, name=rarity.name, color=rarity.color)
                for key, rarity in settings.rarities.items()
            ],
            cards=[
                card_info(settings, card)
                for card in settings.by_rarity(settings.cards)
                if is_equipable(card)
            ],
            all_cards=[
                CatalogCard(
                    id=card.id,
                    name=card.name,
                    kind_name=settings.texts.kinds.of(card.kind),
                    rarity=settings.rarities[card.rarity].name,
                    color=settings.rarities[card.rarity].color,
                    size=card.size if is_equipable(card) else 0,
                )
                for card in settings.by_rarity(settings.cards)
            ],
            packs=[AdminPack(id=pack.id, name=pack.name) for pack in settings.packs],
            default_runs=settings.balancing.default_runs,
            max_duels=settings.balancing.max_duels,
            max_per_side=settings.simulators.max_per_side,
        )
