"""Demo cards and players for a sandbox (``tgame sandbox``) and the tests.

A development tool: no cards ship with the game, and nothing here is used outside a sandbox.

- ``files/``         the collection, copied to the feature's files folder
- ``config.toml``    the feature's config in the sandbox
- ``players.toml``   who plays: see :class:`DemoPlan`
"""

import random
import sqlite3
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from tg_contracts import Viewer
from tg_feature_cards import store
from tg_feature_cards.collections.library import assemble_feature
from tg_feature_cards.domain import roll_pack
from tg_feature_cards.domain.combat import Combatant, combatant, simulate
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import ConfigError, FeatureContext, FeatureDemo
from tg_runtime.settings import read_toml, validate

FOLDER = Path(__file__).parent
FILES = FOLDER / "files"


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)


class DemoPlayer(_Strict):
    name: str
    """Their id is ``dev-<name>``: a dev login with this name shows their cards."""
    character: str | None = None
    """A character card they own and play. Without one, the default character."""
    packs: dict[str, int] = {}
    """Pack id → how many they opened."""


class DemoPlan(_Strict):
    """``players.toml``."""

    seed: int
    """The same seed gives the same cards and duels."""
    duels: int = Field(ge=0)
    """Duels between random players who carry cards."""
    hours_between_duels: float = Field(gt=0)
    """The last one was this long ago."""
    players: list[DemoPlayer]


def load_plan() -> DemoPlan:
    path = FOLDER / "players.toml"
    return validate(DemoPlan, read_toml(path), source=str(path))


async def fill(ctx: FeatureContext[CardsSettings]) -> None:
    """Let the players of the plan open their packs and fight their duels."""
    game = assemble_feature(ctx.feature).game
    if game is None:
        raise ConfigError("The demo collection has no character")
    storage = ctx.open_storage(store.MIGRATIONS)
    await storage.run(partial(_play, game=game, plan=load_plan(), now=datetime.now(UTC)))


def _play(db: sqlite3.Connection, game: CardsGame, plan: DemoPlan, now: datetime) -> None:
    rng = random.Random(plan.seed)
    viewers = [
        Viewer(id=f"dev-{p.name}", login=p.name.lower(), display_name=p.name) for p in plan.players
    ]
    for viewer, player in zip(viewers, plan.players, strict=True):
        store.ensure_player(db, game, viewer, equip=game.auto_equip)
        if player.character is not None:
            store.add_cards(db, viewer.id, [game.character(player.character).id])
            store.set_active_character(db, viewer.id, player.character)
        for pack_id, count in player.packs.items():
            for _ in range(count):
                cards = roll_pack(game.pack_by_id[pack_id], game.cards, rng)
                store.receive_cards(db, game, viewer, cards, equip=game.auto_equip)
    for number in range(plan.duels, 0, -1):
        fought_at = now - timedelta(hours=number * plan.hours_between_duels)
        _duel(db, game, viewers, rng, fought_at)


def _duel(
    db: sqlite3.Connection,
    game: CardsGame,
    viewers: list[Viewer],
    rng: random.Random,
    fought_at: datetime,
) -> None:
    ready = [f for viewer in viewers if (f := _fighter(db, game, viewer)).weapons]
    if len(ready) < 2:
        return
    a, b = rng.sample(ready, 2)
    seed = rng.randrange(2**31)
    result = simulate([[a], [b]], game.combat, random.Random(seed))
    ids = {viewer.display_name: viewer.id for viewer in viewers}
    sides = (ids[a.name], ids[b.name])
    store.record_duel(
        db,
        store.DuelRecord(
            fought_at=fought_at.isoformat(timespec="seconds"),
            seed=seed,
            player_a=sides[0],
            player_b=sides[1],
            character_a=a.character.id,
            character_b=b.character.id,
            winner=None if result.winner is None else sides[result.winner],
            duration=result.duration,
            burned_a=result.burned[a.name],
            burned_b=result.burned[b.name],
        ),
    )


def _fighter(db: sqlite3.Connection, game: CardsGame, viewer: Viewer) -> Combatant:
    _, character_id, loadout = store.player_view(db, game, viewer.id)
    character = game.character_by_id[character_id]
    return combatant(viewer.display_name, character, loadout, game.card_by_id)


demo = FeatureDemo(config=FOLDER / "config.toml", files=FILES, fill=fill)
