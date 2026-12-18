from pathlib import Path

from tg_contracts import ActionTriggered, CompleteRedemption, Message, PlayCue, Viewer
from tg_feature_looter import feature
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus, discover_features


def test_feature_is_discoverable_through_its_entry_point():
    assert discover_features()["looter"] is feature


def test_shipped_defaults_are_valid(tmp_path: Path):
    loaded = feature.load(ConfigStore(tmp_path, environ={}))

    assert loaded.config.actions["open_chest"].triggers
    assert (loaded.assets_dir / loaded.config.cues["item_found"].template).is_file()


async def test_open_chest_plays_cue_and_fulfills_redemption(tmp_path: Path):
    bus = InMemoryBus()
    seen: list[Message] = []

    async def record(message: PlayCue | CompleteRedemption) -> None:
        seen.append(message)

    bus.subscribe(PlayCue, record)
    bus.subscribe(CompleteRedemption, record)
    environ = {"TGAME_FEATURES__LOOTER__SETTINGS__PLACEHOLDER_ITEM": "Golden Spoon"}
    ctx = FeatureContext(feature.load(ConfigStore(tmp_path, environ=environ)), bus)
    feature.setup(ctx)

    await ctx.handlers["looter.open_chest"](
        ActionTriggered(
            action="looter.open_chest",
            viewer=Viewer(id="1", login="alice", display_name="Alice"),
            source="channel_points",
            redemption_id="r-1",
        )
    )

    assert seen == [
        PlayCue(
            message_id=seen[0].message_id,
            created_at=seen[0].created_at,
            cue="looter.item_found",
            data={"viewer": "Alice", "item": "Golden Spoon"},
        ),
        CompleteRedemption(
            message_id=seen[1].message_id,
            created_at=seen[1].created_at,
            redemption_id="r-1",
            outcome="fulfilled",
        ),
    ]
