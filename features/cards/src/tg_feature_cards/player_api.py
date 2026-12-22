"""The player page's API, served under ``/f/cards/api/`` by the game host.

Every route works on the logged-in viewer (``CurrentViewer``); a viewer who never opened a
pack simply has an empty inventory.

- ``GET  /player``                 everything the page shows (see :class:`PlayerData`),
  including duel stats and the latest duels
- ``PUT  /character``              ``{"character": id}``: the active character; ``422`` for
  an unknown character or one the player doesn't own (the default one is always allowed)
- ``PUT  /loadout/{character}``    ``{"slots": {group: [card ids]}}``: a whole loadout;
  ``422`` with ``{"detail": [problem, ...]}`` if it breaks a rule
"""

import sqlite3
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import (
    BaseStats,
    Card,
    CardKind,
    Character,
    Loadout,
    WeaponCard,
    clean_loadout,
    is_equipable,
    loadout_problems,
)
from tg_runtime import CurrentViewer, FeatureStorage

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings


class RarityInfo(BaseModel):
    key: str
    name: str
    color: str


class WeaponInfo(BaseModel):
    weapon_type: str
    action_type: str
    damage: float
    accuracy: float
    cycle_time: float
    reload_time: float
    max_loaded_ammo: int
    crit_multiplier: float


class SlotInfo(BaseModel):
    id: str
    name: str
    amount: int
    kinds: list[CardKind]
    """Empty: any equipable kind."""


class CharacterCardInfo(BaseModel):
    """What a character card shows: its stats and slot groups."""

    stats: BaseStats
    slots: list[SlotInfo]


class PassiveInfo(BaseModel):
    name: str
    description: str


class CardInfo(BaseModel):
    id: str
    kind: CardKind
    kind_name: str
    name: str
    rarity: str
    equipable: bool
    """Whether the card goes into slot groups (weapons and traits; not characters)."""
    size: int | None
    """Slot capacity it takes up; ``None`` for cards that aren't equipable."""
    description: str
    image: str
    """URL of the card's image."""
    weapon: WeaponInfo | None = None
    character: CharacterCardInfo | None = None
    passive: PassiveInfo | None = None
    """The passive of a weapon or character that has one."""


class CharacterInfo(BaseModel):
    id: str
    name: str
    stats: BaseStats
    slots: list[SlotInfo]
    passive: PassiveInfo | None


class DuelInfo(BaseModel):
    """A duel from one player's point of view."""

    id: int
    fought_at: str
    """ISO 8601, UTC."""
    character: str
    """Name of the player's character."""
    opponent: str
    opponent_character: str
    result: Literal["win", "loss", "draw"]
    duration: float
    """Seconds of combat time."""


class DuelStatsInfo(BaseModel):
    wins: int = 0
    losses: int = 0
    draws: int = 0


class PlayerDuels(BaseModel):
    stats: DuelStatsInfo
    history: list[DuelInfo]
    """The latest duels (``duels.page_history``), latest first."""


class PlayerData(BaseModel):
    rarities: list[RarityInfo]
    """From most common to rarest."""
    cards: list[CardInfo]
    """Every card the player owns, rarest first."""
    owned: dict[str, int]
    """Card id → copies owned."""
    characters: list[CharacterInfo]
    """The characters the player may play: the ones they own and the default one."""
    active_character: str
    loadouts: dict[str, Loadout]
    """Character id → its loadout (slot group id → card ids), as the rules allow it today."""
    duels: PlayerDuels


class CharacterChoice(BaseModel):
    character: str


class LoadoutRequest(BaseModel):
    slots: Loadout


def _card_info(settings: CardsSettings, card: Card) -> CardInfo:
    weapon = None
    if isinstance(card, WeaponCard):
        weapon = WeaponInfo.model_validate(card, from_attributes=True)
    character = None
    if isinstance(card, Character):
        character = CharacterCardInfo(stats=card.stats, slots=_slot_infos(card))
    return CardInfo(
        id=card.id,
        kind=card.kind,
        kind_name=settings.texts.kinds.of(card.kind),
        name=card.name,
        rarity=card.rarity,
        equipable=is_equipable(card),
        size=card.size if is_equipable(card) else None,
        description=card.description,
        image=f"/f/cards/assets/{settings.image_of(card)}",
        weapon=weapon,
        character=character,
        passive=_passive_info(card),
    )


def _passive_info(card: Card) -> PassiveInfo | None:
    if not isinstance(card, WeaponCard | Character) or card.passive is None:
        return None
    return PassiveInfo(name=card.passive.name, description=card.passive.description)


def _slot_infos(character: Character) -> list[SlotInfo]:
    return [
        SlotInfo(id=g.id, name=g.name, amount=g.amount, kinds=list(g.kinds))
        for g in character.slots
    ]


def duel_stats_info(db: sqlite3.Connection, player_id: str) -> DuelStatsInfo:
    stats = store.duel_stats(db, player_id)
    if stats is None:
        return DuelStatsInfo()
    return DuelStatsInfo(wins=stats.wins, losses=stats.losses, draws=stats.draws)


def duel_infos(
    db: sqlite3.Connection, settings: CardsSettings, player_id: str, limit: int
) -> list[DuelInfo]:
    """The player's latest duels, with character names (ids of characters no longer there)."""

    def name(character_id: str) -> str:
        character = settings.character_by_id.get(character_id)
        return character.name if character else character_id

    return [
        DuelInfo(
            id=d.id,
            fought_at=d.fought_at,
            character=name(d.character),
            opponent=d.opponent,
            opponent_character=name(d.opponent_character),
            result=d.result,
            duration=d.duration,
        )
        for d in (store.duels_of(db, player_id, limit) if limit > 0 else [])
    ]


def player_data(db: sqlite3.Connection, settings: CardsSettings, viewer: Viewer) -> PlayerData:
    store.ensure_player(db, settings, viewer, equip=settings.auto_equip)
    owned = store.inventory_of(db, viewer.id)
    playable = settings.playable(owned)
    known = settings.by_rarity(
        settings.card_by_id[card_id] for card_id in owned if card_id in settings.card_by_id
    )
    return PlayerData(
        rarities=[
            RarityInfo(key=key, name=rarity.name, color=rarity.color)
            for key, rarity in settings.rarities.items()
        ],
        cards=[_card_info(settings, card) for card in known],
        owned={card.id: owned[card.id] for card in known},
        characters=[
            CharacterInfo(
                id=character.id,
                name=character.name,
                stats=character.stats,
                slots=_slot_infos(character),
                passive=_passive_info(character),
            )
            for character in playable
        ],
        active_character=settings.active_character(
            store.active_character_id(db, viewer.id), owned
        ).id,
        loadouts={
            character.id: clean_loadout(
                character, store.loadout_of(db, viewer.id, character.id), settings.card_by_id
            )
            for character in playable
        },
        duels=PlayerDuels(
            stats=duel_stats_info(db, viewer.id),
            history=duel_infos(db, settings, viewer.id, settings.duels.page_history),
        ),
    )


def player_router(settings: CardsSettings, storage: FeatureStorage) -> APIRouter:
    router = APIRouter()

    @router.get("/player")
    async def player(viewer: CurrentViewer) -> PlayerData:  # pyright: ignore[reportUnusedFunction]
        return await storage.run(lambda db: player_data(db, settings, viewer))

    @router.put("/character")
    async def choose_character(body: CharacterChoice, viewer: CurrentViewer) -> PlayerData:  # pyright: ignore[reportUnusedFunction]
        character = settings.character_by_id.get(body.character)
        if character is None:
            raise HTTPException(422, [f"There is no character {body.character!r}."])

        def choose(db: sqlite3.Connection) -> PlayerData:
            store.ensure_player(db, settings, viewer, equip=settings.auto_equip)
            if not settings.can_play(character.id, store.inventory_of(db, viewer.id)):
                raise HTTPException(422, [f"You don't own {character.name}."])
            store.set_active_character(db, viewer.id, character.id)
            return player_data(db, settings, viewer)

        return await storage.run(choose)

    @router.put("/loadout/{character_id}")
    async def save_loadout(  # pyright: ignore[reportUnusedFunction]
        character_id: str, body: LoadoutRequest, viewer: CurrentViewer
    ) -> PlayerData:
        character = settings.character_by_id.get(character_id)
        if character is None:
            raise HTTPException(404, f"There is no character {character_id!r}.")

        def save(db: sqlite3.Connection) -> PlayerData:
            # Checked inside the transaction, against the cards owned right now.
            store.ensure_player(db, settings, viewer, equip=settings.auto_equip)
            owned = store.inventory_of(db, viewer.id)
            if not settings.can_play(character.id, owned):
                raise HTTPException(422, [f"You don't own {character.name}."])
            problems = loadout_problems(character, body.slots, owned, settings.card_by_id)
            if problems:
                raise HTTPException(422, problems)
            store.replace_loadout(db, viewer.id, character.id, body.slots)
            return player_data(db, settings, viewer)

        return await storage.run(save)

    return router
