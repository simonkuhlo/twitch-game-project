"""The *Boss fight* page: what the boss fight does now, and the buttons that control it."""

import logging
from typing import Literal

from fastapi import APIRouter, HTTPException

from tg_feature_cards.bosses.fight import BossFightRefused, BossFights
from tg_feature_cards.bosses.status import BossFightStatus
from tg_runtime import CurrentAdmin, log_fields

logger = logging.getLogger(__name__)

type Command = Literal["open", "start", "pause", "resume", "cancel"]


def add_boss_fight_routes(router: APIRouter, fights: BossFights) -> None:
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
