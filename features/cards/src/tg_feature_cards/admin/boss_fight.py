"""The *Boss fight* page: who fights in the next boss fight, what the current one does, and the
buttons that control it."""

import logging
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tg_feature_cards.bosses.fight import BossFightRefused, BossFights, BossSetupRefused
from tg_feature_cards.bosses.setup import BossSetup
from tg_feature_cards.bosses.status import BossFightStatus
from tg_runtime import CurrentAdmin, log_fields

logger = logging.getLogger(__name__)

type Command = Literal["open", "start", "pause", "resume", "cancel"]


class SavedBossSetup(BaseModel):
    setup: BossSetup | None
    """``None``: nothing was set up yet."""
    problems: list[str]
    """Why there can't be a fight with it, e.g. because a card is gone."""
    max_allies: int


def add_boss_fight_routes(router: APIRouter, fights: BossFights, *, max_allies: int) -> None:
    def saved_setup() -> SavedBossSetup:
        setup, problems = fights.setup()
        return SavedBossSetup(setup=setup, problems=problems, max_allies=max_allies)

    @router.get("/boss_fight/setup")
    async def get_setup() -> SavedBossSetup:  # pyright: ignore[reportUnusedFunction]
        return saved_setup()

    @router.put("/boss_fight/setup")
    async def save_setup(body: BossSetup, admin: CurrentAdmin) -> SavedBossSetup:  # pyright: ignore[reportUnusedFunction]
        """For the next fight; one that is open or running stays as it is."""
        try:
            await fights.save_setup(body)
        except BossSetupRefused as refused:
            raise HTTPException(422, refused.problems) from refused
        logger.info(
            "Admin %s set up a boss fight against %s with %d allies",
            admin.login,
            body.boss.character,
            len(body.allies),
            extra=log_fields(admin=admin.login),
        )
        return saved_setup()

    @router.get("/boss_fight")
    async def status() -> BossFightStatus:  # pyright: ignore[reportUnusedFunction]
        return fights.status()

    @router.post("/boss_fight/{command}")
    async def control(command: Command, admin: CurrentAdmin) -> BossFightStatus:  # pyright: ignore[reportUnusedFunction]
        try:
            match command:
                case "open":
                    await fights.open_now()
                case "start":
                    fights.start()
                case "pause":
                    await fights.pause()
                case "resume":
                    await fights.resume()
                case "cancel":
                    fights.cancel()
        except BossFightRefused as refused:
            raise HTTPException(409, str(refused)) from refused
        logger.info(
            "Admin %s: %s the boss fight", admin.login, command, extra=log_fields(admin=admin.login)
        )
        return fights.status()
