"""The cards feature's part of the admin area, served under ``/f/cards/api/admin/``.

The game host lets only admins reach these routes. Every route works on one player, by id
(``404`` if the feature has never seen them); changes answer with the player's new
:class:`AdminPlayerData`.

- ``GET    /players/{id}``                     everything the panel shows
- ``PUT    /players/{id}/cards/{card}``        ``{"count": n}``: own exactly n copies (0: none)
- ``POST   /players/{id}/packs/{pack}``        open a pack for them (no overlay, no chat)
- ``PUT    /players/{id}/character``           ``{"character": id}``: the active character
- ``PUT    /players/{id}/loadout/{character}`` ``{"slots": {...}}``: a whole loadout,
  checked like the player page does (``422`` with the problems)
- ``DELETE /players/{id}/cards``               take every card and loadout away
- ``DELETE /players/{id}/duels/{duel}``        forget one duel (both players' stats change)
- ``DELETE /players/{id}/duels``               forget all their duels
"""

import logging
import random
import sqlite3
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import Loadout, clean_loadout, loadout_problems, roll_pack
from tg_runtime import CurrentAdmin, FeatureStorage, log_fields

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings

logger = logging.getLogger(__name__)

DUELS_SHOWN = 50


class AdminCard(BaseModel):
    id: str
    name: str
    kind_name: str
    rarity: str
    """Rarity name."""
    color: str
    owned: int
    known: bool
    """False: the player owns it, but it is no longer in the catalog (shown by id)."""


class AdminSlot(BaseModel):
    id: str
    name: str
    amount: int


class AdminCharacter(BaseModel):
    id: str
    name: str
    slots: list[AdminSlot]
    loadout: Loadout
    """As the rules allow it today."""


class AdminPack(BaseModel):
    id: str
    name: str


class AdminDuel(BaseModel):
    id: int
    fought_at: str
    character: str
    opponent: str
    opponent_character: str
    result: Literal["win", "loss", "draw"]
    duration: float


class AdminStats(BaseModel):
    wins: int
    losses: int
    draws: int


class AdminPlayerData(BaseModel):
    player: Viewer
    cards: list[AdminCard]
    """Every card of the catalog, rarest first, then cards owned but no longer in it."""
    characters: list[AdminCharacter]
    active_character: str
    packs: list[AdminPack]
    stats: AdminStats
    duels: list[AdminDuel]
    """The latest duels, at most ``duels_shown``."""
    duels_shown: int = DUELS_SHOWN


class CardCount(BaseModel):
    count: int = Field(ge=0, le=10_000)


class CharacterChoice(BaseModel):
    character: str


class LoadoutRequest(BaseModel):
    slots: Loadout


class PackOpened(BaseModel):
    cards: list[str]
    """Names of the cards pulled."""
    data: AdminPlayerData


def admin_data(db: sqlite3.Connection, settings: CardsSettings, player: Viewer) -> AdminPlayerData:
    owned = store.inventory_of(db, player.id)
    cards = [
        AdminCard(
            id=card.id,
            name=card.name,
            kind_name=settings.texts.kinds.of(card.kind),
            rarity=settings.rarities[card.rarity].name,
            color=settings.rarities[card.rarity].color,
            owned=owned.get(card.id, 0),
            known=True,
        )
        for card in settings.by_rarity(settings.cards)
    ]
    cards += [
        AdminCard(id=i, name=i, kind_name="?", rarity="?", color="#888", owned=n, known=False)
        for i, n in owned.items()
        if i not in settings.card_by_id
    ]
    stats = store.duel_stats(db, player.id)
    return AdminPlayerData(
        player=player,
        cards=cards,
        characters=[
            AdminCharacter(
                id=character.id,
                name=character.name,
                slots=[AdminSlot(id=g.id, name=g.name, amount=g.amount) for g in character.slots],
                loadout=clean_loadout(
                    character,
                    store.loadout_of(db, player.id, character.id),
                    settings.card_by_id,
                ),
            )
            for character in settings.characters
        ],
        active_character=settings.character(store.active_character_id(db, player.id)).id,
        packs=[AdminPack(id=pack.id, name=pack.name) for pack in settings.packs],
        stats=AdminStats(
            wins=stats.wins if stats else 0,
            losses=stats.losses if stats else 0,
            draws=stats.draws if stats else 0,
        ),
        duels=[
            AdminDuel(
                id=d.id,
                fought_at=d.fought_at,
                character=_character_name(settings, d.character),
                opponent=d.opponent,
                opponent_character=_character_name(settings, d.opponent_character),
                result=d.result,
                duration=d.duration,
            )
            for d in store.duels_of(db, player.id, DUELS_SHOWN)
        ],
    )


def _character_name(settings: CardsSettings, character_id: str) -> str:
    character = settings.character_by_id.get(character_id)
    return character.name if character else character_id


def _player(db: sqlite3.Connection, player_id: str) -> Viewer:
    player = store.player_by_id(db, player_id)
    if player is None:
        raise HTTPException(404, f"The cards feature knows no player {player_id!r}.")
    return player


def admin_router(settings: CardsSettings, storage: FeatureStorage, rng: random.Random) -> APIRouter:
    router = APIRouter()

    @router.get("/players/{player_id}")
    async def player(player_id: str) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        return await storage.run(lambda db: admin_data(db, settings, _player(db, player_id)))

    @router.put("/players/{player_id}/cards/{card_id}")
    async def set_count(  # pyright: ignore[reportUnusedFunction]
        player_id: str, card_id: str, body: CardCount, admin: CurrentAdmin
    ) -> AdminPlayerData:
        def change(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            known = card_id in settings.card_by_id
            if not known and (body.count > 0 or card_id not in store.inventory_of(db, who.id)):
                raise HTTPException(404, f"There is no card {card_id!r}.")
            store.set_card_count(db, who.id, card_id, body.count)
            logger.info(
                "Admin %s set %s's %s to %d",
                admin.login,
                who.login,
                card_id,
                body.count,
                extra=log_fields(admin=admin.login, player=who.id, card=card_id),
            )
            return admin_data(db, settings, who)

        return await storage.run(change)

    @router.post("/players/{player_id}/packs/{pack_id}")
    async def open_pack(  # pyright: ignore[reportUnusedFunction]
        player_id: str, pack_id: str, admin: CurrentAdmin
    ) -> PackOpened:
        pack = settings.pack_by_id.get(pack_id)
        if pack is None:
            raise HTTPException(404, f"There is no pack {pack_id!r}.")
        cards = roll_pack(pack, settings.cards, rng)

        def give(db: sqlite3.Connection) -> PackOpened:
            who = _player(db, player_id)
            store.receive_cards(db, settings, who, cards, equip=settings.auto_equip)
            logger.info(
                "Admin %s opened %s for %s: %s",
                admin.login,
                pack.id,
                who.login,
                ", ".join(card.id for card in cards),
                extra=log_fields(admin=admin.login, player=who.id, pack=pack.id),
            )
            return PackOpened(cards=[c.name for c in cards], data=admin_data(db, settings, who))

        return await storage.run(give)

    @router.put("/players/{player_id}/character")
    async def choose_character(  # pyright: ignore[reportUnusedFunction]
        player_id: str, body: CharacterChoice, admin: CurrentAdmin
    ) -> AdminPlayerData:
        if body.character not in settings.character_by_id:
            raise HTTPException(422, [f"There is no character {body.character!r}."])

        def choose(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            store.set_active_character(db, who.id, body.character)
            logger.info("Admin %s set %s's character to %s", admin.login, who.login, body.character)
            return admin_data(db, settings, who)

        return await storage.run(choose)

    @router.put("/players/{player_id}/loadout/{character_id}")
    async def save_loadout(  # pyright: ignore[reportUnusedFunction]
        player_id: str, character_id: str, body: LoadoutRequest, admin: CurrentAdmin
    ) -> AdminPlayerData:
        character = settings.character_by_id.get(character_id)
        if character is None:
            raise HTTPException(404, f"There is no character {character_id!r}.")

        def save(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            owned = store.inventory_of(db, who.id)
            problems = loadout_problems(character, body.slots, owned, settings.card_by_id)
            if problems:
                raise HTTPException(422, problems)
            store.replace_loadout(db, who.id, character.id, body.slots)
            logger.info("Admin %s changed %s's %s loadout", admin.login, who.login, character.id)
            return admin_data(db, settings, who)

        return await storage.run(save)

    @router.delete("/players/{player_id}/cards")
    async def reset(player_id: str, admin: CurrentAdmin) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        def wipe(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            store.reset_cards(db, who.id)
            logger.info("Admin %s took all cards from %s", admin.login, who.login)
            return admin_data(db, settings, who)

        return await storage.run(wipe)

    @router.delete("/players/{player_id}/duels/{duel_id}")
    async def delete_duel(  # pyright: ignore[reportUnusedFunction]
        player_id: str, duel_id: int, admin: CurrentAdmin
    ) -> AdminPlayerData:
        def forget(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            if store.delete_duels(db, who.id, duel_id) == 0:
                raise HTTPException(404, f"{who.display_name} has no duel {duel_id}.")
            logger.info("Admin %s deleted duel %d of %s", admin.login, duel_id, who.login)
            return admin_data(db, settings, who)

        return await storage.run(forget)

    @router.delete("/players/{player_id}/duels")
    async def delete_duels(player_id: str, admin: CurrentAdmin) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        def forget(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            count = store.delete_duels(db, who.id)
            logger.info("Admin %s deleted all %d duels of %s", admin.login, count, who.login)
            return admin_data(db, settings, who)

        return await storage.run(forget)

    return router
