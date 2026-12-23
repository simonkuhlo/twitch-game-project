"""The cards feature's part of the admin area, served under ``/f/cards/api/admin/``.

The game host lets only admins reach these routes. Those below ``/players`` work on one
player, by id (``404`` if the feature has never seen them); changes answer with the player's new
:class:`AdminPlayerData`.

- ``GET    /players/{id}``                     everything the panel shows
- ``PUT    /players/{id}/cards/{card}``        ``{"count": n}``: own exactly n copies (0: none)
- ``POST   /players/{id}/packs/{pack}``        open a pack for them (no overlay, no chat)
- ``PUT    /players/{id}/character``           ``{"character": id}``: the active character
  (``422`` if the player doesn't own it; the default character is always allowed)
- ``PUT    /players/{id}/loadout/{character}`` ``{"slots": {...}}``: a whole loadout,
  checked like the player page does (``422`` with the problems)
- ``DELETE /players/{id}/cards``               take every card and loadout away
- ``DELETE /players/{id}/duels/{duel}``        forget one duel (both players' stats change)
- ``DELETE /players/{id}/duels``               forget all their duels
- ``GET    /catalog``                          characters and equipable cards, for loadouts
- ``POST   /balance``                          simulate every pair of loadouts (see
  :class:`BalanceRequest`); ``422`` if a loadout can't be built or it's too many duels
- ``POST   /simulate/pack``                    play the pack opening cue; nobody gets cards
- ``POST   /simulate/duel``                    play a test duel's replay (see
  :class:`DuelPreviewRequest`); nothing is recorded
- ``GET    /simulate/fighters?count=n``        random characters with cards that fit them
- ``GET    /simulate/replay``                  the replay settings and their schema
- ``PUT    /simulate/replay``                  save them through the manager
"""

import asyncio
import logging
import random
import sqlite3
from collections.abc import Sequence
from typing import TYPE_CHECKING, Annotated, Protocol

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, JsonValue, ValidationError

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.domain import (
    Card,
    Loadout,
    Pack,
    clean_loadout,
    is_equipable,
    loadout_problems,
    roll_pack,
)
from tg_feature_cards.domain.balance import (
    BalanceReport,
    Contender,
    Matchup,
    balance,
    build_fighter,
    random_loadout,
)
from tg_feature_cards.domain.combat import Combatant, CombatResult, simulate
from tg_feature_cards.duels import ArenaFull, DuelSettings
from tg_feature_cards.player_api import DuelInfo, DuelStatsInfo, duel_infos, duel_stats_info
from tg_feature_cards.replay import DATA_VERSION, ReplaySettings
from tg_feature_cards.saving import SettingsAccess, save_changed, settings_to_change
from tg_runtime import CurrentAdmin, FeatureStorage, NoReplyError, log_fields

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsGame

logger = logging.getLogger(__name__)


class AdminCard(BaseModel):
    id: str
    name: str
    kind_name: str
    rarity: str
    """Rarity name."""
    color: str | None
    """The rarity's color; ``None`` for a card no longer in the catalog."""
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
    playable: bool
    """The player owns it, or it is the default character."""
    slots: list[AdminSlot]
    loadout: Loadout
    """As the rules allow it today."""


class AdminPack(BaseModel):
    id: str
    name: str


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


class PackPreviewer(Protocol):
    async def __call__(self, *, viewer: str, pack: Pack, cards: Sequence[Card]) -> None: ...


class DuelPreviewer(Protocol):
    async def __call__(
        self, *, result: CombatResult, fighters: Sequence[Combatant], replay: ReplaySettings
    ) -> None: ...


class CatalogCharacter(BaseModel):
    id: str
    name: str
    slots: list[AdminSlot]


class CatalogCard(BaseModel):
    id: str
    name: str
    kind_name: str
    rarity: str
    color: str
    size: int


class CatalogSummary(BaseModel):
    characters: list[CatalogCharacter]
    cards: list[CatalogCard]
    """The equipable cards, rarest first."""
    all_cards: list[CatalogCard]
    """Every card, for overlay previews."""
    packs: list[AdminPack]
    """Packs that can be rolled for an overlay preview."""
    default_runs: int
    max_duels: int
    max_per_side: int
    """Fighters on one side of a simulated duel."""


class ContenderRequest(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    character: str
    cards: list[str] = Field(max_length=50)


class BalanceRequest(BaseModel):
    contenders: list[ContenderRequest] = Field(min_length=2, max_length=20)
    runs: int = Field(ge=1, le=100_000)
    """Duels per pair."""
    seed: int | None = None
    """``None``: a random one (the answer tells which)."""


class MatchupInfo(BaseModel):
    wins: int
    losses: int
    draws: int
    win_rate: float
    """Wins / duels, 0 to 1."""
    average_duration: float

    @classmethod
    def of(cls, matchup: Matchup) -> MatchupInfo:
        rate = matchup.wins / matchup.runs if matchup.runs else 0.0
        return cls(
            wins=matchup.wins,
            losses=matchup.losses,
            draws=matchup.draws,
            win_rate=rate,
            average_duration=matchup.average_duration,
        )


class BalanceResult(BaseModel):
    names: list[str]
    runs: int
    seed: int
    matchups: list[list[MatchupInfo | None]]
    """``matchups[i][j]``: contender ``i`` against ``j``; ``null`` on the diagonal."""
    overall: list[MatchupInfo]
    """Each contender against all others."""

    @classmethod
    def of(cls, report: BalanceReport) -> BalanceResult:
        return cls(
            names=list(report.names),
            runs=report.runs,
            seed=report.seed,
            matchups=[[m and MatchupInfo.of(m) for m in row] for row in report.matchups],
            overall=[MatchupInfo.of(report.overall(i)) for i in range(len(report.names))],
        )


class PackPreviewRequest(BaseModel):
    pack: str
    viewer: str = Field(default="Preview", min_length=1, max_length=40)
    cards: list[str] = Field(default_factory=list, max_length=60)
    """Card ids to show. Leave empty to roll from the pack."""


class PackPreviewResult(BaseModel):
    pack: str
    viewer: str
    cards: list[str]
    """Names of the cards shown."""


class DuelPreviewRequest(BaseModel):
    sides: list[list[ContenderRequest]] = Field(min_length=2, max_length=2)
    """The fighters of both sides, each with at least one and at most
    ``simulators.max_per_side``. Names must differ, also between the sides."""
    seed: int | None = None
    replay: ReplaySettings | None = None
    """How to replay it, to try settings out. Omitted: like the running system."""


class RandomFighter(BaseModel):
    character: str
    cards: list[str]


class ReplayOptions(BaseModel):
    """The replay settings, with their schema to build a form from."""

    replay: ReplaySettings
    json_schema: dict[str, JsonValue]
    data_version: int
    """What the replay's template has to be made for (``DATA_VERSION``)."""


class DuelPreviewResult(BaseModel):
    seed: int
    winners: list[str]
    """Names of the winning side, empty for a draw."""
    duration: float
    """Simulated fight length in seconds."""


def admin_data(db: sqlite3.Connection, settings: CardsGame, player: Viewer) -> AdminPlayerData:
    owned = store.inventory_of(db, player.id)
    chosen = store.active_character_id(db, player.id)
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
        AdminCard(id=i, name=i, kind_name="?", rarity="?", color=None, owned=n, known=False)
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
                slots=[AdminSlot(id=g.id, name=g.name, amount=g.amount) for g in character.slots],
                loadout=clean_loadout(
                    character,
                    store.loadout_of(db, player.id, character.id),
                    settings.card_by_id,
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
    )


def _player(db: sqlite3.Connection, player_id: str) -> Viewer:
    player = store.player_by_id(db, player_id)
    if player is None:
        raise HTTPException(404, f"The cards feature knows no player {player_id!r}.")
    return player


def admin_router(
    settings: CardsGame,
    storage: FeatureStorage,
    rng: random.Random,
    *,
    preview_pack: PackPreviewer | None = None,
    preview_duel: DuelPreviewer | None = None,
    access: SettingsAccess | None = None,
) -> APIRouter:
    router = APIRouter()

    @router.get("/catalog")
    async def catalog() -> CatalogSummary:  # pyright: ignore[reportUnusedFunction]
        return CatalogSummary(
            characters=[
                CatalogCharacter(
                    id=c.id,
                    name=c.name,
                    slots=[AdminSlot(id=g.id, name=g.name, amount=g.amount) for g in c.slots],
                )
                for c in settings.characters
            ],
            cards=[
                CatalogCard(
                    id=card.id,
                    name=card.name,
                    kind_name=settings.texts.kinds.of(card.kind),
                    rarity=settings.rarities[card.rarity].name,
                    color=settings.rarities[card.rarity].color,
                    size=card.size,
                )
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

    @router.post("/balance")
    async def run_balance(body: BalanceRequest, admin: CurrentAdmin) -> BalanceResult:  # pyright: ignore[reportUnusedFunction]
        size = len(body.contenders)
        duels = size * (size - 1) // 2 * body.runs
        if duels > settings.balancing.max_duels:
            raise HTTPException(
                422,
                [
                    f"That's {duels} duels; at most {settings.balancing.max_duels} "
                    "(balancing.max_duels). Use fewer runs or loadouts."
                ],
            )
        seed = body.seed if body.seed is not None else rng.randrange(1_000_000)
        contenders = [Contender(c.name, c.character, tuple(c.cards)) for c in body.contenders]
        try:
            # A thread, so the event loop (overlay cues, chat) keeps running meanwhile.
            report = await asyncio.to_thread(
                balance, settings, settings.combat, contenders, runs=body.runs, seed=seed
            )
        except ValueError as error:
            raise HTTPException(422, [str(error)]) from None
        logger.info(
            "Admin %s simulated %d duels between %d loadouts",
            admin.login,
            duels,
            size,
            extra=log_fields(admin=admin.login, duels=duels),
        )
        return BalanceResult.of(report)

    @router.post("/simulate/pack")
    async def simulate_pack(body: PackPreviewRequest, admin: CurrentAdmin) -> PackPreviewResult:  # pyright: ignore[reportUnusedFunction]
        if preview_pack is None:
            raise HTTPException(503, "The overlay simulator is not available here.")
        pack = settings.pack_by_id.get(body.pack)
        if pack is None:
            raise HTTPException(404, f"There is no pack {body.pack!r}.")
        if body.cards:
            unknown = [card_id for card_id in body.cards if card_id not in settings.card_by_id]
            if unknown:
                raise HTTPException(422, [f"Unknown card id {card_id!r}." for card_id in unknown])
            cards = [settings.card_by_id[card_id] for card_id in body.cards]
        else:
            cards = roll_pack(pack, settings.cards, rng)
        await preview_pack(viewer=body.viewer, pack=pack, cards=cards)
        logger.info(
            "Admin %s previewed pack %s (%d cards)",
            admin.login,
            pack.id,
            len(cards),
            extra=log_fields(admin=admin.login, pack=pack.id),
        )
        return PackPreviewResult(pack=pack.name, viewer=body.viewer, cards=[c.name for c in cards])

    @router.post("/simulate/duel")
    async def simulate_duel(body: DuelPreviewRequest, admin: CurrentAdmin) -> DuelPreviewResult:  # pyright: ignore[reportUnusedFunction]
        if preview_duel is None:
            raise HTTPException(503, "The overlay simulator is not available here.")
        most = settings.simulators.max_per_side
        if any(not 1 <= len(side) <= most for side in body.sides):
            raise HTTPException(422, [f"Each side needs 1 to {most} fighters."])
        names = [fighter.name for side in body.sides for fighter in side]
        if len(set(names)) < len(names):
            raise HTTPException(422, ["Every fighter needs a different name."])
        sides: list[list[Combatant]] = [[], []]
        for side, requested in zip(sides, body.sides, strict=True):
            for f in requested:
                try:
                    side.append(build_fighter(settings, f.character, f.cards, f.name))
                except ValueError as error:
                    raise HTTPException(422, [f"{f.name}: {error}"]) from None
        fighters = [fighter for side in sides for fighter in side]
        seed = body.seed if body.seed is not None else rng.randrange(1_000_000)
        result = await asyncio.to_thread(simulate, sides, settings.combat, random.Random(seed))
        try:
            await preview_duel(
                result=result, fighters=fighters, replay=body.replay or settings.duels.replay
            )
        except ArenaFull as error:
            raise HTTPException(409, str(error)) from None
        logger.info(
            "Admin %s previewed a duel (%s vs %s, seed %d)",
            admin.login,
            *(", ".join(fighter.name for fighter in side) for side in sides),
            seed,
            extra=log_fields(admin=admin.login, seed=seed),
        )
        winners = [] if result.winner is None else [f.name for f in sides[result.winner]]
        return DuelPreviewResult(seed=seed, winners=winners, duration=result.duration)

    @router.get("/simulate/fighters")
    async def random_fighters(  # pyright: ignore[reportUnusedFunction]
        count: Annotated[int, Query(ge=1, le=100)] = 1,
    ) -> list[RandomFighter]:
        """Random characters with random cards that fit them."""
        picked = [random_loadout(settings, rng) for _ in range(count)]
        return [RandomFighter(character=c, cards=list(cards)) for c, cards in picked]

    @router.get("/simulate/replay")
    async def replay_options() -> ReplayOptions:  # pyright: ignore[reportUnusedFunction]
        """The replay settings as saved now; without a manager, what the system runs with."""
        replay = settings.duels.replay
        if access is not None:
            try:
                saved = (await access.read_settings()).settings or {}
                replay = DuelSettings.model_validate(saved.get("duels", {})).replay
            except NoReplyError, ValidationError:
                pass
        return ReplayOptions(
            replay=replay,
            json_schema=ReplaySettings.model_json_schema(),
            data_version=DATA_VERSION,
        )

    @router.put("/simulate/replay")
    async def save_replay(body: ReplaySettings, admin: CurrentAdmin) -> ReplaySettings:  # pyright: ignore[reportUnusedFunction]
        if access is None:
            raise HTTPException(503, "The settings can't be saved here.")
        saved, version = await settings_to_change(access, ("duels", "replay"))
        duels = saved.get("duels")
        duels = duels if isinstance(duels, dict) else {}
        await save_changed(
            access,
            {**saved, "duels": {**duels, "replay": body.model_dump(mode="json")}},
            version,
            refused="The replay settings can't be saved",
        )
        logger.info(
            "Admin %s changed the replay settings",
            admin.login,
            extra=log_fields(admin=admin.login),
        )
        return body

    @router.get("/players/{player_id}")
    async def player(player_id: str) -> AdminPlayerData:  # pyright: ignore[reportUnusedFunction]
        return await storage.run(lambda db: admin_data(db, settings, _player(db, player_id)))

    @router.put("/players/{player_id}/cards/{card_id:path}")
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

    @router.post("/players/{player_id}/packs/{pack_id:path}")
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
        character = settings.character_by_id.get(body.character)
        if character is None:
            raise HTTPException(422, [f"There is no character {body.character!r}."])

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
