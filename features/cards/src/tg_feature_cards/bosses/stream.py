"""Connects the parts of boss fights: the actions, the fight and the scenes."""

import asyncio
import random
import time
from collections.abc import Awaitable, Callable

from tg_contracts import ServiceStateChanged
from tg_feature_cards.bosses.fight import JOIN, OPEN, BossFights
from tg_feature_cards.bosses.scenes import BossFightScenes
from tg_feature_cards.duels.stream import Duels
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureContext, FeatureStorage


def setup_boss_fights(
    ctx: FeatureContext[CardsSettings],
    storage: FeatureStorage,
    game: CardsGame,
    duels: Duels,
    *,
    rng: random.Random | None = None,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> BossFights:
    """Register the boss fight's actions, and let it follow the scene. ``rng``, ``now`` and
    ``sleep`` can be replaced in tests."""
    fights = BossFights(ctx, storage, game, duels, rng=rng or random.Random(), now=now, sleep=sleep)
    scenes = BossFightScenes(ctx, fights, game.boss_fight.scenes, now=now, sleep=sleep)
    ctx.on_start(fights.load_setup)
    ctx.on_start(scenes.follow)
    ctx.subscribe(ServiceStateChanged, fights.on_service_state)
    ctx.action(OPEN, fights.open)
    ctx.action(JOIN, fights.join)
    fights.switch_actions()
    return fights
