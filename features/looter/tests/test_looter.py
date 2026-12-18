import random
import sqlite3
from collections import Counter
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from tg_contracts import (
    ActionTriggered,
    CompleteRedemption,
    Message,
    PlayCue,
    SendChatMessage,
    Viewer,
)
from tg_feature_looter import LooterSettings, feature
from tg_feature_looter.feature import CHAT_MESSAGE_LIMIT, format_inventory
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus, discover_features

ALICE = Viewer(id="1", login="alice", display_name="Alice")


def defaults(tmp_path: Path) -> LooterSettings:
    return feature.load(ConfigStore(tmp_path, environ={})).settings


def pool(**overrides: Any) -> LooterSettings:
    raw: dict[str, Any] = {
        "rarities": {
            "common": {"name": "Common", "weight": 3, "color": "#AAAAAA"},
            "rare": {"name": "Rare", "weight": 1, "color": "#0000FF"},
        },
        "items": [
            {"id": "stick", "name": "Stick", "rarity": "common"},
            {"id": "stone", "name": "Stone", "rarity": "common", "weight": 3},
            {"id": "gem", "name": "Gem", "rarity": "rare"},
        ],
    }
    return LooterSettings.model_validate(raw | overrides)


# --- Feature package ---------------------------------------------------------------


def test_feature_is_discoverable_through_its_entry_point():
    assert discover_features()["looter"] is feature


def test_shipped_defaults_are_valid(tmp_path: Path):
    loaded = feature.load(ConfigStore(tmp_path, environ={}))

    assert loaded.config.actions["open_chest"].triggers
    assert loaded.config.actions["show_inventory"].triggers
    assert (loaded.assets_dir / loaded.config.cues["item_found"].template).is_file()
    assert (loaded.assets_dir / loaded.settings.default_image).is_file()
    for item in loaded.settings.items:
        assert item.image is None or (loaded.assets_dir / item.image).is_file()


# --- Pool and roll ------------------------------------------------------------------


def test_roll_is_deterministic_with_a_seed():
    settings = pool()
    first = [settings.roll(random.Random(7)).id for _ in range(1)]
    rng_a, rng_b = random.Random(42), random.Random(42)
    assert [settings.roll(rng_a).id for _ in range(50)] == [
        settings.roll(rng_b).id for _ in range(50)
    ]
    assert first == [settings.roll(random.Random(7)).id]


def test_roll_follows_rarity_and_item_weights():
    settings = pool()
    rng = random.Random(1234)
    counts = Counter(settings.roll(rng).id for _ in range(20_000))

    # Rarity: common 3/4, rare 1/4. Within common: stick 1/4, stone 3/4.
    assert counts["gem"] / 20_000 == pytest.approx(0.25, abs=0.015)
    assert counts["stick"] / 20_000 == pytest.approx(0.75 * 0.25, abs=0.015)
    assert counts["stone"] / 20_000 == pytest.approx(0.75 * 0.75, abs=0.015)


def test_rarity_with_weight_zero_is_never_rolled():
    settings = pool(
        rarities={
            "common": {"name": "Common", "weight": 1, "color": "#AAAAAA"},
            "rare": {"name": "Rare", "weight": 0, "color": "#0000FF"},
        }
    )
    rng = random.Random(5)
    assert {settings.roll(rng).id for _ in range(500)} == {"stick", "stone"}


def test_shipped_pool_weights_are_percentages(tmp_path: Path):
    settings = defaults(tmp_path)
    rng = random.Random(99)
    rarities = Counter(settings.roll(rng).rarity for _ in range(50_000))
    assert rarities["legendary"] / 50_000 == pytest.approx(0.01, abs=0.003)
    assert rarities["common"] / 50_000 == pytest.approx(0.60, abs=0.01)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"items": [{"id": "x", "name": "X", "rarity": "nope"}]}, "unknown rarity 'nope'"),
        (
            {"items": [{"id": "x", "name": "X", "rarity": "common"}] * 2},
            "item ids must be unique: x",
        ),
        ({"items": [{"id": "x", "name": "X", "rarity": "common"}]}, "'rare' has a weight but no"),
        ({"items": []}, "at least 1 item"),
        ({"inventory": {"reply": "{viewr}: {items}"}}, "unknown or broken placeholder"),
    ],
)
def test_invalid_pools_are_rejected(overrides: dict[str, Any], message: str):
    with pytest.raises(ValidationError, match=message):
        pool(**overrides)


# --- Inventory reply ----------------------------------------------------------------


def test_inventory_lists_rarest_first_with_counts():
    text = format_inventory(pool(), "Alice", {"stick": 1, "gem": 1, "stone": 4, "gone": 2})
    assert text == "Alice's inventory: Gem, Stick, 4x Stone, 2x gone"


def test_empty_inventory_has_its_own_text():
    assert format_inventory(pool(), "Alice", {}) == "Alice hasn't found anything yet. Open a chest!"


def test_long_inventory_is_shortened_to_one_chat_message():
    items = [
        {"id": f"i{n:03}", "name": f"Item number {n:03}", "rarity": "common"} for n in range(80)
    ]
    settings = pool(
        items=items, rarities={"common": {"name": "C", "weight": 1, "color": "#AAAAAA"}}
    )
    text = format_inventory(settings, "Alice", {f"i{n:03}": 1 for n in range(80)})

    assert len(text) <= CHAT_MESSAGE_LIMIT
    assert text.startswith("Alice's inventory: Item number 000, ")
    assert text.endswith("more")


# --- Actions, with a real database --------------------------------------------------


class Harness:
    def __init__(self, tmp_path: Path) -> None:
        self.bus = InMemoryBus()
        self.seen: list[Message] = []
        loaded = feature.load(ConfigStore(tmp_path / "config", environ={}))
        self.ctx = FeatureContext(loaded, self.bus, data_dir=tmp_path / "data")
        self.db_path = tmp_path / "data" / "looter.sqlite3"

        async def record(message: Message) -> None:
            self.seen.append(message)

        for message_type in (PlayCue, CompleteRedemption, SendChatMessage):
            self.bus.subscribe(message_type, record)
        feature.setup(self.ctx)

    async def trigger(self, action: str, **fields: Any) -> None:
        event = ActionTriggered(action=f"looter.{action}", viewer=ALICE, **fields)
        await self.ctx.handlers[event.action](event)

    def of[M: Message](self, message_type: type[M]) -> list[M]:
        return [m for m in self.seen if isinstance(m, message_type)]


@pytest.fixture
async def harness(tmp_path: Path) -> AsyncGenerator[Harness]:
    harness = Harness(tmp_path)
    yield harness
    await harness.ctx.close()


async def test_open_chest_stores_item_plays_cue_and_fulfills(harness: Harness):
    await harness.trigger("open_chest", source="channel_points", redemption_id="r-1")

    [cue] = harness.of(PlayCue)
    assert cue.cue == "looter.item_found"
    assert cue.data["viewer"] == "Alice"
    assert {"item", "rarity", "color", "image"} <= cue.data.keys()
    assert [(c.redemption_id, c.outcome) for c in harness.of(CompleteRedemption)] == [
        ("r-1", "fulfilled")
    ]
    with sqlite3.connect(harness.db_path) as db:
        rows = db.execute("SELECT viewer_id, count FROM inventory").fetchall()
    assert rows == [("1", 1)]


async def test_inventory_counts_chests_across_restarts(tmp_path: Path):
    first = Harness(tmp_path)
    for _ in range(3):
        await first.trigger("open_chest", source="dev")
    await first.ctx.close()

    second = Harness(tmp_path)  # a restart: new context, same database file
    await second.trigger("show_inventory", source="chat_command", chat_message_id="m-1")
    await second.ctx.close()

    [reply] = second.of(SendChatMessage)
    assert reply.text.startswith("Alice's inventory: ")
    assert reply.reply_to_message_id == "m-1"
    found = [c.data["item"] for c in first.of(PlayCue)]
    for name in found:
        assert str(name) in reply.text


async def test_empty_inventory_reply(harness: Harness):
    await harness.trigger("show_inventory", source="chat_command", chat_message_id="m-1")
    assert [m.text for m in harness.of(SendChatMessage)] == [
        "Alice hasn't found anything yet. Open a chest!"
    ]


async def test_storage_failure_refunds_the_redemption(harness: Harness):
    harness.db_path.parent.mkdir(parents=True, exist_ok=True)
    harness.db_path.mkdir()  # a folder where the database file should be: opening fails

    with pytest.raises(sqlite3.Error):
        await harness.trigger("open_chest", source="channel_points", redemption_id="r-1")

    assert harness.of(PlayCue) == []
    assert [(c.redemption_id, c.outcome) for c in harness.of(CompleteRedemption)] == [
        ("r-1", "canceled")
    ]
