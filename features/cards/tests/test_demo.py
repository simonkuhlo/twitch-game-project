"""The demo data a sandbox starts with."""

import sqlite3
from contextlib import closing
from pathlib import Path

from tg_feature_cards import feature
from tg_feature_cards.collections.library import assemble_feature
from tg_feature_cards.demo import FILES, demo, load_plan
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus


async def test_the_demo_players_own_cards_and_fought_duels(tmp_path: Path):
    config = tmp_path / "config" / "features"
    config.mkdir(parents=True)
    (config / "cards.toml").write_bytes(demo.config.read_bytes())
    data = tmp_path / "data"
    (data / "cards").mkdir(parents=True)
    FILES.copy_into(tmp_path)
    (tmp_path / "files" / "collections").rename(data / "cards" / "collections")
    loaded = feature.load(ConfigStore(tmp_path / "config", environ={}), data_dir=data)
    assert assemble_feature(loaded).warnings == []
    assert demo.fill is not None

    ctx = FeatureContext(loaded, InMemoryBus(), data_dir=data)
    await demo.fill(ctx)
    await ctx.close()

    plan = load_plan()
    with closing(sqlite3.connect(data / "cards.sqlite3")) as db:
        players = db.execute("SELECT id, character FROM players").fetchall()
        assert dict(players) == {f"dev-{p.name}": p.character for p in plan.players}
        assert db.execute("SELECT COUNT(DISTINCT player_id) FROM loadouts").fetchone() == (
            len(players),
        ), "everyone carries something"
        assert db.execute("SELECT COUNT(*) FROM duels").fetchone() == (plan.duels,)
        assert db.execute("SELECT COUNT(DISTINCT winner) FROM duels").fetchone()[0] > 1
