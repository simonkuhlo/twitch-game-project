"""The feature as the game host runs it: config, actions, database, cues and chat."""

import random
import sqlite3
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
from tg_feature_cards import CardsSettings, feature
from tg_feature_cards.chat import CHAT_MESSAGE_LIMIT, ChatTexts, format_collection
from tg_feature_cards.domain import roll_pack
from tg_feature_cards.feature import reveal_data
from tg_runtime import ConfigError, ConfigStore, FeatureContext, InMemoryBus, discover_features

ALICE = Viewer(id="1", login="alice", display_name="Alice")


def defaults(tmp_path: Path) -> CardsSettings:
    return feature.load(ConfigStore(tmp_path, environ={})).settings


# --- Feature package -----------------------------------------------------------------


def test_feature_is_discoverable_through_its_entry_point():
    assert discover_features()["cards"] is feature


def test_shipped_defaults_are_valid_and_their_files_exist(tmp_path: Path):
    loaded = feature.load(ConfigStore(tmp_path, environ={}))
    settings = loaded.settings

    assert set(loaded.config.actions) == {
        "open_pack",
        "show_collection",
        "show_loadout",
        "duel",
        "accept_duel",
        "decline_duel",
        "duel_stats",
        "duel_leaderboard",
    }
    assert (loaded.assets_dir / loaded.config.cues["pack_opened"].template).is_file()
    for card in settings.cards:
        assert (loaded.assets_dir / settings.image_of(card)).is_file()
    assert (loaded.assets_dir / settings.images.pack).is_file()
    packs = {trigger.args["pack"] for trigger in loaded.config.actions["open_pack"].triggers}
    assert packs == set(settings.pack_by_id)


def test_every_shipped_pack_can_be_rolled(tmp_path: Path):
    settings = defaults(tmp_path)
    rng = random.Random(3)
    for pack in settings.packs:
        for _ in range(200):
            assert all(pack.allows(card) for card in roll_pack(pack, settings.cards, rng))


def test_broken_placeholder_in_a_chat_text_is_rejected():
    with pytest.raises(ValidationError, match="unknown or broken placeholder"):
        ChatTexts(collection="{viewr}: {cards}")


# --- Pack triggers -------------------------------------------------------------------


def context(tmp_path: Path, config: str = "") -> Context:
    folder = tmp_path / "config" / "features"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cards.toml").write_text(config, encoding="utf-8")
    loaded = feature.load(ConfigStore(tmp_path / "config", environ={}))
    return Context(loaded, InMemoryBus(), data_dir=tmp_path / "data")


class Context(FeatureContext[CardsSettings]):
    """Remembers its bus, so tests can listen on it."""

    def __init__(self, loaded: Any, bus: InMemoryBus, *, data_dir: Path) -> None:
        super().__init__(loaded, bus, data_dir=data_dir)
        self.bus = bus


@pytest.mark.parametrize(
    "args",
    ["{}", '{ pack = "nope" }'],
)
def test_open_pack_triggers_must_name_a_known_pack(tmp_path: Path, args: str):
    ctx = context(
        tmp_path,
        "[actions.open_pack]\n"
        f'triggers = [{{ kind = "chat_command", command = "open", args = {args} }}]\n',
    )
    with pytest.raises(ConfigError, match=r"args\.pack"):
        feature.setup(ctx)


# --- Reveal --------------------------------------------------------------------------


def test_reveal_splits_cards_into_pages(tmp_path: Path):
    settings = CardsSettings.model_validate(
        defaults(tmp_path).model_dump() | {"reveal": {"cards_per_page": 2, "page_ms": 1000}}
    )
    weapons = [card for card in settings.cards if card.kind == "weapon"]
    cards = [*weapons[:4], settings.character_by_id["sharpshooter"]]

    data = reveal_data(settings, "Alice", settings.packs[0], cards)

    assert data["page_count"] == 3
    pages = data["pages"]
    assert isinstance(pages, list)
    assert [
        len(page["cards"])
        for page in pages
        if isinstance(page, dict) and isinstance(page["cards"], list)
    ] == [2, 2, 1]
    first: Any = pages[0]
    assert first["cards"][0] == {
        "name": cards[0].name,
        "kind": "Weapon",
        "rarity": "Common",
        "color": "#B8B8B8",
        "image": "images/weapon.svg",
        "description": "",
    }
    last: Any = pages[2]
    assert last["cards"][0] == {
        "name": "Sharpshooter",
        "kind": "Character",
        "rarity": "Rare",
        "color": settings.rarities["rare"].color,
        "image": "images/character.svg",
        "description": "",
    }


# --- Actions, with a real database ---------------------------------------------------


class Harness:
    def __init__(self, tmp_path: Path, config: str = "") -> None:
        self.ctx = context(tmp_path, config)
        self.bus = self.ctx.bus
        self.db_path = tmp_path / "data" / "cards.sqlite3"
        self.seen: list[Message] = []

        async def record(message: Message) -> None:
            self.seen.append(message)

        for message_type in (PlayCue, CompleteRedemption, SendChatMessage):
            self.bus.subscribe(message_type, record)
        feature.setup(self.ctx)

    async def trigger(self, action: str, **fields: Any) -> None:
        event = ActionTriggered(action=f"cards.{action}", viewer=ALICE, **fields)
        await self.ctx.handlers[event.action](event)

    def of[M: Message](self, message_type: type[M]) -> list[M]:
        return [m for m in self.seen if isinstance(m, message_type)]

    def rows(self, sql: str) -> list[Any]:
        with sqlite3.connect(self.db_path) as db:
            return db.execute(sql).fetchall()


@pytest.fixture
async def harness(tmp_path: Path) -> AsyncGenerator[Harness]:
    harness = Harness(tmp_path)
    yield harness
    await harness.ctx.close()


async def test_open_pack_stores_cards_plays_cue_and_fulfills(harness: Harness):
    await harness.trigger(
        "open_pack", source="channel_points", redemption_id="r-1", args={"pack": "armory"}
    )

    [cue] = harness.of(PlayCue)
    assert cue.cue == "cards.pack_opened"
    assert cue.data["viewer"] == "Alice"
    assert cue.data["pack"] == "Armory Pack"
    count = cue.data["count"]
    assert isinstance(count, int)
    assert count in (2, 3)
    assert cue.duration_ms == 6000  # one page
    assert [(c.redemption_id, c.outcome) for c in harness.of(CompleteRedemption)] == [
        ("r-1", "fulfilled")
    ]
    assert sum(n for (n,) in harness.rows("SELECT count FROM inventory")) == count


async def test_pulled_cards_are_auto_equipped(harness: Harness):
    await harness.trigger("open_pack", source="dev", args={"pack": "armory"})

    owned = harness.rows("SELECT card_id, count FROM inventory")
    equipped = harness.rows("SELECT character, slot, card_id FROM loadouts ORDER BY position")
    # The gunslinger has three weapon slots, so all 2-3 weapons fit.
    assert sorted(card for _, _, card in equipped) == sorted(
        card for card, n in owned for _ in range(n)
    )
    assert {(character, slot) for character, slot, _ in equipped} == {("gunslinger", "weapons")}


async def test_auto_equip_can_be_switched_off(tmp_path: Path):
    harness = Harness(tmp_path, "[settings]\nauto_equip = false\n")
    await harness.trigger("open_pack", source="dev", args={"pack": "armory"})
    await harness.ctx.close()

    assert harness.rows("SELECT * FROM inventory")
    assert harness.rows("SELECT * FROM loadouts") == []


async def test_unknown_pack_raises_so_the_host_refunds(harness: Harness):
    with pytest.raises(ValueError, match="no pack 'nope'"):
        await harness.trigger(
            "open_pack", source="channel_points", redemption_id="r-1", args={"pack": "nope"}
        )
    assert harness.of(PlayCue) == []
    assert harness.of(CompleteRedemption) == []


async def test_storage_failure_raises_before_anything_is_shown(harness: Harness):
    harness.db_path.parent.mkdir(parents=True, exist_ok=True)
    harness.db_path.mkdir()  # a folder where the database file should be: opening fails

    with pytest.raises(sqlite3.Error):
        await harness.trigger("open_pack", source="dev", args={"pack": "starter"})

    assert harness.of(PlayCue) == []


async def test_collection_and_loadout_survive_a_restart(tmp_path: Path):
    first = Harness(tmp_path)
    for _ in range(3):
        await first.trigger("open_pack", source="dev", args={"pack": "armory"})
    await first.ctx.close()

    second = Harness(tmp_path)  # a restart: new context, same database file
    await second.trigger("show_collection", source="chat_command", chat_message_id="m-1")
    await second.trigger("show_loadout", source="chat_command", chat_message_id="m-2")
    await second.ctx.close()

    collection, loadout = second.of(SendChatMessage)
    assert collection.text.startswith("Alice's cards: ")
    assert collection.reply_to_message_id == "m-1"
    for cue in first.of(PlayCue):
        pages: Any = cue.data["pages"]
        for card in pages[0]["cards"]:
            assert card["name"] in collection.text
    assert loadout.text.startswith("Alice plays Gunslinger: Weapons: ")
    assert "| Traits: - | Burn traits: - | Universal: " in loadout.text  # armory: weapons only
    assert loadout.reply_to_message_id == "m-2"


async def test_empty_collection_reply(harness: Harness):
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m-1")
    assert [m.text for m in harness.of(SendChatMessage)] == ["Alice has no cards yet. Open a pack!"]


# --- Chat texts ----------------------------------------------------------------------


def test_collection_lists_rarest_first_with_counts(tmp_path: Path):
    settings = defaults(tmp_path)
    owned = {"pocket_pistol": 1, "resilience": 1, "hunting_rifle": 3, "gone": 2}
    text = format_collection(settings, settings.texts, "Alice", owned)
    assert text == "Alice's cards: Resilience, 3x Hunting Rifle, Pocket Pistol, 2x gone"


def test_long_collection_is_shortened_to_one_chat_message(tmp_path: Path):
    base = defaults(tmp_path)
    weapon = next(card for card in base.cards if card.kind == "weapon")
    cards = [
        {**weapon.model_dump(), "id": f"c{n:03}", "name": f"Card number {n:03}"} for n in range(80)
    ] + [character.model_dump() for character in base.characters]
    settings = CardsSettings.model_validate(base.model_dump() | {"cards": cards, "packs": []})
    text = format_collection(settings, settings.texts, "Alice", {f"c{n:03}": 1 for n in range(80)})

    assert len(text) <= CHAT_MESSAGE_LIMIT
    assert text.startswith("Alice's cards: Card number 000, ")
    assert text.endswith("more")


async def test_new_player_gets_starter_cards_once(tmp_path: Path):
    config = """
[settings]
starter_cards = { pocket_pistol = 2, quick_hand = 1 }
"""
    first = Harness(tmp_path, config)
    await first.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await first.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await first.ctx.close()

    collection, loadout = first.of(SendChatMessage)
    assert "2x Pocket Pistol" in collection.text
    assert "Quick Hand" in collection.text
    assert "Pocket Pistol" in loadout.text
    assert "Quick Hand" in loadout.text

    # Existing player is not granted again (and not duplicated on next sighting).
    second = Harness(tmp_path, config)
    await second.trigger("show_collection", source="chat_command", chat_message_id="m3")
    await second.ctx.close()
    [collection2] = second.of(SendChatMessage)
    assert collection2.text == collection.text


async def test_existing_player_does_not_get_newly_configured_starters(tmp_path: Path):
    before = Harness(tmp_path)
    await before.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await before.ctx.close()
    [msg] = before.of(SendChatMessage)
    assert msg.text == "Alice has no cards yet. Open a pack!"

    after = Harness(tmp_path, "[settings]\nstarter_cards = { pocket_pistol = 1 }\n")
    await after.trigger("show_collection", source="chat_command", chat_message_id="m2")
    await after.ctx.close()
    [msg2] = after.of(SendChatMessage)
    assert msg2.text == "Alice has no cards yet. Open a pack!"


async def test_starter_cards_respect_auto_equip(tmp_path: Path):
    config = """
[settings]
auto_equip = false
starter_cards = { pocket_pistol = 1 }
"""
    harness = Harness(tmp_path, config)
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await harness.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await harness.ctx.close()
    collection, loadout = harness.of(SendChatMessage)
    assert "Pocket Pistol" in collection.text
    assert "Weapons: -" in loadout.text


async def test_a_starter_character_is_owned_but_not_equipped(tmp_path: Path):
    harness = Harness(tmp_path, "[settings]\nstarter_cards = { sharpshooter = 1 }\n")
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await harness.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await harness.ctx.close()
    collection, loadout = harness.of(SendChatMessage)
    assert "Sharpshooter" in collection.text
    # Owning it makes it playable; the player still plays the default until they switch.
    assert loadout.text.startswith("Alice plays Gunslinger:")
    assert "Sharpshooter" not in loadout.text
