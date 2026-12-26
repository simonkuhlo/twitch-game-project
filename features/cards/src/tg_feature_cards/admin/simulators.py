"""The *Simulators* page: play the overlay cues without a viewer, and set how duels are replayed.
Nothing here changes what players own."""

import asyncio
import logging
import random
from collections.abc import Sequence
from typing import Annotated, Protocol

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, JsonValue, ValidationError

from tg_feature_cards.admin.catalog import ContenderRequest
from tg_feature_cards.domain import Card, Loadout, Pack
from tg_feature_cards.domain.balance import build_fighter, random_loadout
from tg_feature_cards.domain.combat import Combatant, CombatResult, simulate
from tg_feature_cards.duels.queue import ArenaFull
from tg_feature_cards.duels.replay import DATA_VERSION, ReplaySettings
from tg_feature_cards.duels.settings import DuelSettings
from tg_feature_cards.saving import SettingsAccess, save_changed, settings_to_change
from tg_feature_cards.settings import CardsGame
from tg_runtime import CurrentAdmin, NoReplyError, log_fields

logger = logging.getLogger(__name__)


class PackPreviewer(Protocol):
    async def __call__(self, *, viewer: str, pack: Pack, cards: Sequence[Card]) -> None: ...


class DuelPreviewer(Protocol):
    async def __call__(
        self, *, result: CombatResult, fighters: Sequence[Combatant], replay: ReplaySettings
    ) -> None: ...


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
    loadout: Loadout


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


def add_simulator_routes(
    router: APIRouter,
    settings: CardsGame,
    rng: random.Random,
    *,
    preview_pack: PackPreviewer | None,
    preview_duel: DuelPreviewer | None,
    access: SettingsAccess | None,
) -> None:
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
            cards = settings.roll(pack, rng)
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
                    side.append(build_fighter(settings, f.character, f.loadout, f.name))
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
        """Random characters with random cards that fit them. No bosses, and nothing players
        can't use."""
        picked = [random_loadout(settings, rng) for _ in range(count)]
        return [RandomFighter(character=c, loadout=loadout) for c, loadout in picked]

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
