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
from collections import Counter
from collections.abc import Mapping

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import (
    ActionCard,
    BaseStats,
    Card,
    CardKind,
    Character,
    Loadout,
    WeaponCard,
    is_equipable,
)
from tg_feature_cards.duels.history import DuelInfo, DuelStatsInfo, duel_infos, duel_stats_info
from tg_feature_cards.settings import CardsGame, image_url
from tg_runtime import CurrentViewer, FeatureStorage


class RarityInfo(BaseModel):
    key: str
    name: str
    color: str


class ActionInfo(BaseModel):
    """What every action card shows, weapons included."""

    cycle_time: float
    conditions: list[str]
    """When it can be used, besides its cycle time. In words, for viewers."""


class WeaponInfo(BaseModel):
    weapon_type: str
    fire_mode: str
    damage: float
    accuracy: float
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
    """Whether the card goes into slot groups (all but characters and bosses). On the
    player page also whether players may do that: not with trophies."""
    restriction: str | None
    """What is written on a card players can't use, e.g. "Trophy"."""
    size: int | None
    """Slot capacity it takes up; ``None`` for characters and bosses."""
    description: str
    image: str
    """URL of the card's image."""
    action: ActionInfo | None = None
    """Only for action cards, weapons included."""
    weapon: WeaponInfo | None = None
    character: CharacterCardInfo | None = None
    passive: PassiveInfo | None = None
    """The passive of an action card or character that has one."""


class MissingCards(BaseModel):
    """Cards the player doesn't own yet. Only what may be known about them: which cards they
    are stays a surprise, so no names, ids or images."""

    kind: CardKind
    kind_name: str
    rarity: str
    count: int


class CharacterInfo(BaseModel):
    id: str
    name: str
    stats: BaseStats
    slots: list[SlotInfo]
    passive: PassiveInfo | None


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
    missing: list[MissingCards]
    """The cards of the game the player doesn't own but could get, by rarity (rarest first)
    and kind."""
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


def card_info(settings: CardsGame, card: Card, *, for_player: bool = False) -> CardInfo:
    """``for_player``: with what players may do; otherwise every card can be used."""
    action = None
    if isinstance(card, ActionCard):
        action = ActionInfo(
            cycle_time=card.cycle_time, conditions=settings.texts.conditions.of(card)
        )
    weapon = None
    if isinstance(card, WeaponCard):
        weapon = WeaponInfo.model_validate(card, from_attributes=True)
    character = None
    if isinstance(card, Character):
        character = CharacterCardInfo(stats=card.stats, slots=slot_infos(card))
    return CardInfo(
        id=card.id,
        kind=card.kind,
        kind_name=settings.texts.kinds.of(card.kind),
        name=card.name,
        rarity=card.rarity,
        equipable=is_equipable(card) and (not for_player or card.id in settings.usable_by_id),
        restriction=settings.texts.restrictions.of(settings.availability(card)),
        size=card.size if is_equipable(card) else None,
        description=card.description,
        image=image_url(settings, card),
        action=action,
        weapon=weapon,
        character=character,
        passive=_passive_info(card),
    )


def _passive_info(card: Card) -> PassiveInfo | None:
    if not isinstance(card, ActionCard | Character) or card.passive is None:
        return None
    return PassiveInfo(name=card.passive.name, description=card.passive.description)


def slot_infos(character: Character) -> list[SlotInfo]:
    return [
        SlotInfo(id=g.id, name=g.name, amount=g.amount, kinds=list(g.kinds))
        for g in character.slots
    ]


def _missing_cards(settings: CardsGame, owned: Mapping[str, int]) -> list[MissingCards]:
    counts: Counter[tuple[str, CardKind]] = Counter()
    counts.update(
        (c.rarity, c.kind)
        for c in settings.cards
        if c.id not in owned and settings.availability(c) != "unobtainable"
    )
    rarities = list(settings.rarities)
    # A fixed order, so that it doesn't tell where in the catalog the cards are.
    groups = sorted(counts, key=lambda group: (-rarities.index(group[0]), group[1]))
    return [
        MissingCards(
            kind=kind,
            kind_name=settings.texts.kinds.of(kind),
            rarity=rarity,
            count=counts[rarity, kind],
        )
        for rarity, kind in groups
    ]


def player_data(db: sqlite3.Connection, settings: CardsGame, viewer: Viewer) -> PlayerData:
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
        cards=[card_info(settings, card, for_player=True) for card in known],
        owned={card.id: owned[card.id] for card in known},
        missing=_missing_cards(settings, owned),
        characters=[
            CharacterInfo(
                id=character.id,
                name=character.name,
                stats=character.stats,
                slots=slot_infos(character),
                passive=_passive_info(character),
            )
            for character in playable
        ],
        active_character=settings.active_character(
            store.active_character_id(db, viewer.id), owned
        ).id,
        loadouts={
            character.id: settings.player_loadout(
                character, store.loadout_of(db, viewer.id, character.id)
            )
            for character in playable
        },
        duels=PlayerDuels(
            stats=duel_stats_info(db, viewer.id),
            history=duel_infos(db, settings, viewer.id, settings.duels.page_history),
        ),
    )


def player_router(settings: CardsGame, storage: FeatureStorage) -> APIRouter:
    router = APIRouter()

    @router.get("/player")
    async def player(viewer: CurrentViewer) -> PlayerData:  # pyright: ignore[reportUnusedFunction]
        return await storage.run(lambda db: player_data(db, settings, viewer))

    @router.put("/character")
    async def choose_character(body: CharacterChoice, viewer: CurrentViewer) -> PlayerData:  # pyright: ignore[reportUnusedFunction]
        character = settings.character_by_id.get(body.character)
        if character is None:
            raise HTTPException(422, [f"There is no character {body.character!r}."])
        if character.id not in settings.usable_by_id:
            raise HTTPException(422, [f"{character.name} can't be played."])

        def choose(db: sqlite3.Connection) -> PlayerData:
            store.ensure_player(db, settings, viewer, equip=settings.auto_equip)
            if not settings.can_play(character.id, store.inventory_of(db, viewer.id)):
                raise HTTPException(422, [f"You don't own {character.name}."])
            store.set_active_character(db, viewer.id, character.id)
            return player_data(db, settings, viewer)

        return await storage.run(choose)

    @router.put("/loadout/{character_id:path}")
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
            problems = settings.player_loadout_problems(character, body.slots, owned)
            if problems:
                raise HTTPException(422, problems)
            store.replace_loadout(db, viewer.id, character.id, body.slots)
            return player_data(db, settings, viewer)

        return await storage.run(save)

    return router
