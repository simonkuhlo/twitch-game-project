"""The *Balancing* page: every pair of loadouts fights many simulated duels."""

import asyncio
import logging
import random

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from tg_feature_cards.admin.catalog import ContenderRequest
from tg_feature_cards.domain.balance import BalanceReport, Contender, Matchup, balance
from tg_feature_cards.settings import CardsGame
from tg_runtime import CurrentAdmin, log_fields

logger = logging.getLogger(__name__)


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


def add_balancing_routes(router: APIRouter, settings: CardsGame, rng: random.Random) -> None:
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
