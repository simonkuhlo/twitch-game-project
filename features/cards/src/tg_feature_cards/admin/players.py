"""The feature's tabs on a player: cards, characters, loadouts, duels and boss
fights, all editable."""

import logging
import random
import sqlite3

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.admin.catalog import AdminPack
from tg_feature_cards.bosses.history import BossFightInfo, boss_fight_infos
from tg_feature_cards.domain import (
    CardKind,
    Loadout,
    is_equipable,
)
from tg_feature_cards.duels.history import DuelInfo, DuelStatsInfo, duel_infos, duel_stats_info
from tg_feature_cards.player_api import SlotInfo, slot_infos
from tg_feature_cards.settings import CardsGame, image_url
from tg_runtime import CurrentAdmin, FeatureStorage, log_fields

logger = logging.getLogger(__name__)


class AdminCard(BaseModel):
    id: str
    name: str
    kind: CardKind | None
    """``None``, like ``image``, for a card no longer in the catalog."""
    kind_name: str
    image: str | None
    """URL of the card's image."""
    rarity: str
    """Rarity name."""
    size: int | None
    """Slots it takes; ``None`` for characters and cards no longer in the catalog."""
    color: str | None
    """The rarity's color; ``None`` for a card no longer in the catalog."""
    restriction: str | None
    """What is written on a card players can't use, e.g. "Trophy"."""
    obtainable: bool
    """False: nobody can be given (more) copies."""
    owned: int
    known: bool
    """False: the player owns it, but it is no longer in the catalog (shown by id)."""


class AdminCharacter(BaseModel):
    id: str
    name: str
    playable: bool
    """The player owns it, or it is the default character. Never for a trophy."""
    slots: list[SlotInfo]
    loadout: Loadout
    """As the rules allow it today."""


class AdminPlayerData(BaseModel):
    player: Viewer
    cards: list[AdminCard]
    """Every card of the catalog, rarest first, then cards owned but no longer in it."""
    characters: list[AdminCharacter]
    """Every character, playable or not (loadouts of characters no longer owned are kept)."""
    active_character: str
    """The character the player plays."""
    chosen_character: str | None
    """The stored choice; differs from ``active_character`` while they don't own it."""
    packs: list[AdminPack]
    stats: DuelStatsInfo
    duels: list[DuelInfo]
    """The latest duels, at most ``duels_shown``."""
    duels_shown: int
    """``duels.admin_history``."""
    boss_fights: list[BossFightInfo]
    """The latest boss fights, at most ``boss_fights_shown``."""
    boss_fights_shown: int
    """``boss_fight.admin_history``."""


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


def admin_data(db: sqlite3.Connection, settings: CardsGame, player: Viewer) -> AdminPlayerData:
    owned = store.inventory_of(db, player.id)
    chosen = store.active_character_id(db, player.id)
    cards = [
        AdminCard(
            id=card.id,
            name=card.name,
            kind=card.kind,
            kind_name=settings.texts.kinds.of(card.kind),
            image=image_url(settings, card),
            rarity=settings.rarities[card.rarity].name,
            size=card.size if is_equipable(card) else None,
            color=settings.rarities[card.rarity].color,
            restriction=settings.texts.restrictions.of(settings.availability(card)),
            obtainable=settings.availability(card) != "unobtainable",
            owned=owned.get(card.id, 0),
            known=True,
        )
        for card in settings.by_rarity(settings.cards)
    ]
    cards += [
        AdminCard(
            id=i,
            name=i,
            kind=None,
            kind_name="?",
            image=None,
            rarity="?",
            size=None,
            color=None,
            restriction=None,
            obtainable=False,
            owned=n,
            known=False,
        )
        for i, n in owned.items()
        if i not in settings.card_by_id
    ]
    return AdminPlayerData(
        player=player,
        cards=cards,
        characters=[
            AdminCharacter(
                id=character.id,
                name=character.name,
                playable=settings.can_play(character.id, owned),
                slots=slot_infos(character),
                loadout=settings.player_loadout(
                    character, store.loadout_of(db, player.id, character.id)
                ),
            )
            for character in settings.characters
        ],
        active_character=settings.active_character(chosen, owned).id,
        chosen_character=chosen,
        packs=[AdminPack(id=pack.id, name=pack.name) for pack in settings.packs],
        stats=duel_stats_info(db, player.id),
        duels=duel_infos(db, settings, player.id, settings.duels.admin_history),
        duels_shown=settings.duels.admin_history,
        boss_fights=boss_fight_infos(db, settings, player.id, settings.boss_fight.admin_history),
        boss_fights_shown=settings.boss_fight.admin_history,
    )


def _player(db: sqlite3.Connection, player_id: str) -> Viewer:
    player = store.player_by_id(db, player_id)
    if player is None:
        raise HTTPException(404, f"The cards feature knows no player {player_id!r}.")
    return player


def add_player_routes(
    router: APIRouter, settings: CardsGame, storage: FeatureStorage, rng: random.Random
) -> None:
    @router.get("/players/{player_id}")
    async def player(player_id: str) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        return await storage.run(lambda db: admin_data(db, settings, _player(db, player_id)))

    @router.put("/players/{player_id}/cards/{card_id:path}")
    async def set_count(  # pyright: ignore[reportUnusedFunction]
        player_id: str, card_id: str, body: CardCount, admin: CurrentAdmin
    ) -> AdminPlayerData:
        def change(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            owned = store.inventory_of(db, who.id).get(card_id, 0)
            card = settings.card_by_id.get(card_id)
            if card is None and (body.count > 0 or owned == 0):
                raise HTTPException(404, f"There is no card {card_id!r}.")
            if (
                card is not None
                and body.count > owned
                and settings.availability(card) == "unobtainable"
            ):
                raise HTTPException(422, [f"{card.name} is unobtainable: players can't get it."])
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

    @router.post("/players/{player_id}/packs/{pack_id:path}")
    async def open_pack(  # pyright: ignore[reportUnusedFunction]
        player_id: str, pack_id: str, admin: CurrentAdmin
    ) -> PackOpened:
        pack = settings.pack_by_id.get(pack_id)
        if pack is None:
            raise HTTPException(404, f"There is no pack {pack_id!r}.")
        cards = settings.roll(pack, rng)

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
        character = settings.character_by_id.get(body.character)
        if character is None:
            raise HTTPException(422, [f"There is no character {body.character!r}."])
        if character.id not in settings.usable_by_id:
            raise HTTPException(422, [f"{character.name} can't be played."])

        def choose(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            if not settings.can_play(character.id, store.inventory_of(db, who.id)):
                raise HTTPException(
                    422, [f"{who.display_name} doesn't own {character.name}. Give the card first."]
                )
            store.set_active_character(db, who.id, body.character)
            logger.info("Admin %s set %s's character to %s", admin.login, who.login, body.character)
            return admin_data(db, settings, who)

        return await storage.run(choose)

    @router.put("/players/{player_id}/loadout/{character_id:path}")
    async def save_loadout(  # pyright: ignore[reportUnusedFunction]
        player_id: str, character_id: str, body: LoadoutRequest, admin: CurrentAdmin
    ) -> AdminPlayerData:
        character = settings.character_by_id.get(character_id)
        if character is None:
            raise HTTPException(404, f"There is no character {character_id!r}.")

        def save(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            owned = store.inventory_of(db, who.id)
            problems = settings.player_loadout_problems(character, body.slots, owned)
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

    @router.delete("/players/{player_id}/boss_fights/{fight_id}")
    async def delete_boss_fight(  # pyright: ignore[reportUnusedFunction]
        player_id: str, fight_id: int, admin: CurrentAdmin
    ) -> AdminPlayerData:
        def forget(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            if store.delete_boss_fights(db, who.id, fight_id) == 0:
                raise HTTPException(404, f"{who.display_name} has no boss fight {fight_id}.")
            logger.info("Admin %s deleted boss fight %d of %s", admin.login, fight_id, who.login)
            return admin_data(db, settings, who)

        return await storage.run(forget)

    @router.delete("/players/{player_id}/boss_fights")
    async def delete_boss_fights(player_id: str, admin: CurrentAdmin) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        def forget(db: sqlite3.Connection) -> AdminPlayerData:
            who = _player(db, player_id)
            count = store.delete_boss_fights(db, who.id)
            logger.info("Admin %s deleted all %d boss fights of %s", admin.login, count, who.login)
            return admin_data(db, settings, who)

        return await storage.run(forget)
