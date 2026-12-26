"""The feature as the game host runs it: config, actions, database, cues and chat."""

import random
import re
import sqlite3
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, get_args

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
from tg_feature_cards import CardsGame, CardsSettings, feature
from tg_feature_cards.chat import ChatTexts, format_player_page
from tg_feature_cards.domain import CardKind, Character, WeaponCard, roll_pack
from tg_feature_cards.reveal import reveal_data
from tg_feature_cards.settings import RevealSettings
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus, discover_features

ALICE = Viewer(id="1", login="alice", display_name="Alice")


# --- Feature package -----------------------------------------------------------------


def test_feature_is_discoverable_through_its_entry_point():
    assert discover_features()["cards"] is feature


def test_shipped_defaults_are_valid_and_their_files_exist(tmp_path: Path):
    loaded = feature.load(ConfigStore(tmp_path, environ={}))
    settings = loaded.settings

    assert set(loaded.config.actions) == {
        "open_pack",
        "show_inventory",
        "show_loadout",
        "duel",
        "accept_duel",
        "decline_duel",
        "duel_stats",
        "duel_leaderboard",
        "open_boss_fight",
        "join_boss_fight",
    }
    assert (loaded.assets_dir / loaded.config.cues["pack_opened"].template).is_file()
    for variant in get_args(RevealSettings.model_fields["card_variant"].annotation):
        assert (loaded.assets_dir / "cues" / f"card-{variant}.html").is_file()
    for kind in get_args(CardKind):  # each card face includes one file per kind
        assert (loaded.assets_dir / "cues" / "card-details" / f"{kind}.html").is_file()
        assert (loaded.assets_dir / "cues" / "card-compact" / f"{kind}.html").is_file()
    for template in (loaded.assets_dir / "cues").rglob("*.html"):  # fixed {{> includes }}
        for include in re.findall(r"\{\{>\s*([^\s{}]+)\s*\}\}", template.read_text("utf-8")):
            assert (loaded.assets_dir / include).is_file(), f"{template.name}: {include}"
    for kind in get_args(CardKind):
        assert (loaded.assets_dir / settings.images.of(kind)).is_file()
    assert (loaded.assets_dir / settings.images.pack).is_file()
    assert settings.collections == ()
    assert loaded.config.actions["open_pack"].triggers == ()
    trigger = loaded.config.actions["show_inventory"].triggers[0]
    assert trigger.kind == "chat_command"
    assert trigger.command == "inventory"


def test_every_pack_of_a_valid_collection_can_be_rolled(demo_game: CardsGame):
    settings = demo_game
    rng = random.Random(3)
    for pack in settings.packs:
        for _ in range(200):
            assert all(pack.allows(card) for card in roll_pack(pack, settings.cards, rng))


def test_broken_placeholder_in_a_chat_text_is_rejected():
    with pytest.raises(ValidationError, match="unknown or broken placeholder"):
        ChatTexts(player_page="{viewr}: {url}")


# --- Pack triggers -------------------------------------------------------------------


def context(
    tmp_path: Path,
    environ: dict[str, str],
    config: str = "",
    *,
    page_url: str | None = "http://localhost:8092/f/cards/",
) -> Context:
    folder = tmp_path / "config" / "features"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cards.toml").write_text(config, encoding="utf-8")
    loaded = feature.load(
        ConfigStore(tmp_path / "config", environ=environ), data_dir=tmp_path / "data"
    )
    return Context(loaded, InMemoryBus(), data_dir=tmp_path / "data", page_url=page_url)


class Context(FeatureContext[CardsSettings]):
    """Remembers its bus, so tests can listen on it."""

    def __init__(
        self,
        loaded: Any,
        bus: InMemoryBus,
        *,
        data_dir: Path,
        page_url: str | None = "http://localhost:8092/f/cards/",
    ) -> None:
        super().__init__(loaded, bus, data_dir=data_dir, page_url=lambda: page_url)
        self.bus = bus


# --- Reveal --------------------------------------------------------------------------


def test_reveal_card_variant_is_configurable(demo_game: CardsGame):
    settings = CardsGame.model_validate(
        demo_game.model_dump() | {"reveal": {"card_variant": "detailed"}}
    )
    data = reveal_data(settings, "Alice", settings.packs[0], settings.cards[:1])
    assert data["variant"] == "detailed"
    with pytest.raises(ValidationError):
        RevealSettings.model_validate({"card_variant": "huge"})


def test_reveal_includes_passives(demo_game: CardsGame):
    settings = demo_game
    cards = [settings.card_by_id[i] for i in ("heirloom_rifle", "survivor", "thick_skull")]
    pages: Any = reveal_data(settings, "Alice", settings.packs[0], cards)["pages"]
    rifle, survivor, passive = pages[0]["cards"]
    assert rifle["passive"]["name"] == "Zeroed In"
    assert "damage" in rifle["passive"]["description"]
    assert survivor["passive"]["name"] == "Not Today"
    assert passive["passive"] is None


def test_reveal_splits_cards_into_pages(demo_game: CardsGame):
    settings = CardsGame.model_validate(
        demo_game.model_dump() | {"reveal": {"cards_per_page": 2, "page_ms": 1000}}
    )
    weapons = [card for card in settings.cards if card.kind == "weapon"]
    cards = [*weapons[:4], settings.character_by_id["sharpshooter"]]

    data = reveal_data(settings, "Alice", settings.packs[0], cards)

    assert data["page_count"] == 3
    assert data["variant"] == "compact"
    pages = data["pages"]
    assert isinstance(pages, list)
    assert [
        len(page["cards"])
        for page in pages
        if isinstance(page, dict) and isinstance(page["cards"], list)
    ] == [2, 2, 1]
    first_card = cards[0]
    assert isinstance(first_card, WeaponCard)
    last_card = cards[-1]
    assert isinstance(last_card, Character)
    first: Any = pages[0]
    assert first["cards"][0] == {
        "name": first_card.name,
        "kind": "weapon",
        "kind_name": "Weapon",
        "rarity": "Common",
        "color": "#B8B8B8",
        "image": "images/weapon.svg",
        "description": "",
        "passive": None,
        "size": first_card.size,
        "action": {"cycle_time": first_card.cycle_time, "conditions": []},
        "weapon": {
            "weapon_type": first_card.weapon_type,
            "fire_mode": first_card.fire_mode,
            "damage": first_card.damage,
            "accuracy": first_card.accuracy,
            "reload_time": first_card.reload_time,
            "max_loaded_ammo": first_card.max_loaded_ammo,
            "crit_multiplier": first_card.crit_multiplier,
        },
        "character": None,
    }
    last: Any = pages[2]
    assert last["cards"][0] == {
        "name": "Sharpshooter",
        "kind": "character",
        "kind_name": "Character",
        "rarity": "Rare",
        "color": settings.rarities["rare"].color,
        "image": "images/character.svg",
        "description": "",
        "passive": None,
        "size": None,
        "action": None,
        "weapon": None,
        "character": {
            "stats": last_card.stats.model_dump(),
            "slots": [{"name": g.name, "amount": g.amount} for g in last_card.slots],
        },
    }


# --- Actions, with a real database ---------------------------------------------------


class Harness:
    def __init__(
        self,
        tmp_path: Path,
        environ: dict[str, str],
        config: str = "",
        *,
        page_url: str | None = "http://localhost:8092/f/cards/",
    ) -> None:
        self.ctx = context(tmp_path, environ, config, page_url=page_url)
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
async def harness(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
) -> AsyncGenerator[Harness]:
    harness = Harness(tmp_path, environ)
    yield harness
    await harness.ctx.close()


async def test_open_pack_stores_cards_plays_cue_and_fulfills(harness: Harness):
    await harness.trigger(
        "open_pack", source="channel_points", redemption_id="r-1", args={"pack": "demo/armory"}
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
    await harness.trigger("open_pack", source="dev", args={"pack": "demo/armory"})

    owned = harness.rows("SELECT card_id, count FROM inventory")
    equipped = harness.rows("SELECT character, slot, card_id FROM loadouts ORDER BY position")
    # The gunslinger has three weapon slots, so all 2-3 weapons fit.
    assert sorted(card for _, _, card in equipped) == sorted(
        card for card, n in owned for _ in range(n)
    )
    assert {(character, slot) for character, slot, _ in equipped} == {
        ("demo/gunslinger", "weapons")
    }


async def test_auto_equip_can_be_switched_off(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(tmp_path, environ, "[settings]\nauto_equip = false\n")
    await harness.trigger("open_pack", source="dev", args={"pack": "demo/armory"})
    await harness.ctx.close()

    assert harness.rows("SELECT * FROM inventory")
    assert harness.rows("SELECT * FROM loadouts") == []


async def test_a_pack_that_is_not_there_is_refunded(harness: Harness):
    await harness.trigger(
        "open_pack", source="channel_points", redemption_id="r-1", args={"pack": "gone/starter"}
    )
    assert harness.of(PlayCue) == []
    assert [(c.redemption_id, c.outcome) for c in harness.of(CompleteRedemption)] == [
        ("r-1", "canceled")
    ]


async def test_storage_failure_raises_before_anything_is_shown(harness: Harness):
    harness.db_path.parent.mkdir(parents=True, exist_ok=True)
    harness.db_path.mkdir()  # a folder where the database file should be: opening fails

    with pytest.raises(sqlite3.Error):
        await harness.trigger("open_pack", source="dev", args={"pack": "demo/starter"})

    assert harness.of(PlayCue) == []


async def test_inventory_command_posts_player_page_link(harness: Harness):
    await harness.trigger("show_inventory", source="chat_command", chat_message_id="m-1")

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, manage your cards here: http://localhost:8092/f/cards/"
    assert message.reply_to_message_id == "m-1"


async def test_inventory_command_uses_configured_url_and_text(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(
        tmp_path,
        environ,
        '[settings]\nplayer_page_url = "https://example.test/cards"\n'
        '[settings.texts]\nplayer_page = "{viewer}: {url}"\n',
    )
    await harness.trigger("show_inventory", source="chat_command")
    await harness.ctx.close()

    assert [m.text for m in harness.of(SendChatMessage)] == ["Alice: https://example.test/cards"]


async def test_inventory_command_uses_page_url_from_context(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(tmp_path, environ, page_url="http://localhost:9999/f/cards/")
    await harness.trigger("show_inventory", source="chat_command")
    await harness.ctx.close()

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, manage your cards here: http://localhost:9999/f/cards/"


async def test_inventory_command_sends_configured_message_when_url_unavailable(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(tmp_path, environ, page_url=None)
    await harness.trigger("show_inventory", source="chat_command", chat_message_id="m-1")
    await harness.ctx.close()

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, the player page is not running right now."
    assert message.reply_to_message_id == "m-1"


async def test_inventory_command_unavailable_message_is_configurable(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(
        tmp_path,
        environ,
        '[settings.texts]\nplayer_page_unavailable = "{viewer}: no page"\n',
        page_url=None,
    )
    await harness.trigger("show_inventory", source="chat_command")
    await harness.ctx.close()

    assert [m.text for m in harness.of(SendChatMessage)] == ["Alice: no page"]


async def test_inventory_and_loadout_survive_a_restart(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    first = Harness(tmp_path, environ)
    for _ in range(3):
        await first.trigger("open_pack", source="dev", args={"pack": "demo/armory"})
    await first.ctx.close()

    second = Harness(tmp_path, environ)  # a restart: new context, same database file
    await second.trigger("show_inventory", source="chat_command", chat_message_id="m-1")
    await second.trigger("show_loadout", source="chat_command", chat_message_id="m-2")
    await second.ctx.close()

    link, loadout = second.of(SendChatMessage)
    assert link.text == "Alice, manage your cards here: http://localhost:8092/f/cards/"
    assert link.reply_to_message_id == "m-1"
    assert loadout.text.startswith("Alice plays Gunslinger: Weapons: ")
    assert "| Passives: - | Consumables: - | Universal: " in loadout.text  # armory: weapons only
    assert loadout.reply_to_message_id == "m-2"


# --- Chat texts ----------------------------------------------------------------------


def test_player_page_text_is_formatted():
    text = format_player_page(
        ChatTexts(player_page="{viewer} -> {url}"), "Alice", "https://example.test"
    )
    assert text == "Alice -> https://example.test"


async def test_new_player_gets_starter_cards_once(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    config = """
[settings]
starter_cards = { "demo/pocket_pistol" = 2, "demo/quick_hand" = 1 }
"""
    first = Harness(tmp_path, environ, config)
    await first.trigger("show_inventory", source="chat_command", chat_message_id="m1")
    await first.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await first.ctx.close()

    _link, loadout = first.of(SendChatMessage)
    assert "Pocket Pistol" in loadout.text
    assert "Quick Hand" in loadout.text
    assert first.rows("SELECT card_id, count FROM inventory ORDER BY card_id") == [
        ("demo/pocket_pistol", 2),
        ("demo/quick_hand", 1),
    ]

    # Existing player is not granted again (and not duplicated on next sighting).
    second = Harness(tmp_path, environ, config)
    await second.trigger("show_loadout", source="chat_command", chat_message_id="m3")
    await second.ctx.close()
    [loadout2] = second.of(SendChatMessage)
    assert loadout2.text == loadout.text
    assert second.rows("SELECT card_id, count FROM inventory ORDER BY card_id") == [
        ("demo/pocket_pistol", 2),
        ("demo/quick_hand", 1),
    ]


async def test_existing_player_does_not_get_newly_configured_starters(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    before = Harness(tmp_path, environ)
    await before.trigger("show_inventory", source="chat_command", chat_message_id="m1")
    await before.ctx.close()
    assert before.rows("SELECT * FROM inventory") == []

    after = Harness(tmp_path, environ, '[settings]\nstarter_cards = { "demo/pocket_pistol" = 1 }\n')
    await after.trigger("show_inventory", source="chat_command", chat_message_id="m2")
    await after.ctx.close()
    assert after.rows("SELECT * FROM inventory") == []


async def test_starter_cards_respect_auto_equip(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    config = """
[settings]
auto_equip = false
starter_cards = { "demo/pocket_pistol" = 1 }
"""
    harness = Harness(tmp_path, environ, config)
    await harness.trigger("show_inventory", source="chat_command", chat_message_id="m1")
    await harness.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await harness.ctx.close()
    _link, loadout = harness.of(SendChatMessage)
    assert harness.rows("SELECT card_id, count FROM inventory") == [("demo/pocket_pistol", 1)]
    assert "Weapons: -" in loadout.text


async def test_a_starter_character_is_owned_but_not_equipped(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    harness = Harness(
        tmp_path, environ, '[settings]\nstarter_cards = { "demo/sharpshooter" = 1 }\n'
    )
    await harness.trigger("show_inventory", source="chat_command", chat_message_id="m1")
    await harness.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await harness.ctx.close()
    _link, loadout = harness.of(SendChatMessage)
    assert harness.rows("SELECT card_id, count FROM inventory") == [("demo/sharpshooter", 1)]
    # Owning it makes it playable; the player still plays the default until they switch.
    assert loadout.text.startswith("Alice plays Gunslinger:")
    assert "Sharpshooter" not in loadout.text
