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
from tg_feature_cards import CardsSettings, feature
from tg_feature_cards.chat import ChatTexts, format_player_page
from tg_feature_cards.domain import CardKind, Character, WeaponCard, roll_pack
from tg_feature_cards.feature import RevealSettings, reveal_data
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
    for variant in get_args(RevealSettings.model_fields["card_variant"].annotation):
        assert (loaded.assets_dir / "cues" / f"card-{variant}.html").is_file()
    for kind in get_args(CardKind):  # each card face includes one file per kind
        assert (loaded.assets_dir / "cues" / "card-details" / f"{kind}.html").is_file()
        assert (loaded.assets_dir / "cues" / "card-compact" / f"{kind}.html").is_file()
    for template in (loaded.assets_dir / "cues").rglob("*.html"):  # fixed {{> includes }}
        for include in re.findall(r"\{\{>\s*([^\s{}]+)\s*\}\}", template.read_text("utf-8")):
            assert (loaded.assets_dir / include).is_file(), f"{template.name}: {include}"
    for card in settings.cards:
        assert (loaded.assets_dir / settings.image_of(card)).is_file()
    assert (loaded.assets_dir / settings.images.pack).is_file()
    packs = {trigger.args["pack"] for trigger in loaded.config.actions["open_pack"].triggers}
    assert packs == set(settings.pack_by_id)
    trigger = loaded.config.actions["show_collection"].triggers[0]
    assert trigger.kind == "chat_command"
    assert trigger.command == "inventory"


def test_every_shipped_pack_can_be_rolled(tmp_path: Path):
    settings = defaults(tmp_path)
    rng = random.Random(3)
    for pack in settings.packs:
        for _ in range(200):
            assert all(pack.allows(card) for card in roll_pack(pack, settings.cards, rng))


def test_broken_placeholder_in_a_chat_text_is_rejected():
    with pytest.raises(ValidationError, match="unknown or broken placeholder"):
        ChatTexts(player_page="{viewr}: {url}")


# --- Pack triggers -------------------------------------------------------------------


def context(
    tmp_path: Path, config: str = "", *, page_url: str | None = "http://localhost:8092/f/cards/"
) -> Context:
    folder = tmp_path / "config" / "features"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cards.toml").write_text(config, encoding="utf-8")
    loaded = feature.load(ConfigStore(tmp_path / "config", environ={}))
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


@pytest.mark.parametrize(
    "args",
    ["{}", '{ pack = "nope" }'],
)
def test_open_pack_triggers_must_name_a_known_pack(tmp_path: Path, args: str):
    with pytest.raises(ConfigError, match=r"actions\.open_pack\.triggers\.0\.args\.pack"):
        context(
            tmp_path,
            "[actions.open_pack]\n"
            f'triggers = [{{ kind = "chat_command", command = "open", args = {args} }}]\n',
        )


# --- Reveal --------------------------------------------------------------------------


def test_reveal_card_variant_is_configurable(tmp_path: Path):
    settings = CardsSettings.model_validate(
        defaults(tmp_path).model_dump() | {"reveal": {"card_variant": "detailed"}}
    )
    data = reveal_data(settings, "Alice", settings.packs[0], settings.cards[:1])
    assert data["variant"] == "detailed"
    with pytest.raises(ValidationError):
        RevealSettings.model_validate({"card_variant": "huge"})


def test_reveal_includes_passives(tmp_path: Path):
    settings = defaults(tmp_path)
    cards = [settings.card_by_id[i] for i in ("heirloom_rifle", "survivor", "thick_skull")]
    pages: Any = reveal_data(settings, "Alice", settings.packs[0], cards)["pages"]
    rifle, survivor, trait = pages[0]["cards"]
    assert rifle["passive"]["name"] == "Zeroed In"
    assert "damage" in rifle["passive"]["description"]
    assert survivor["passive"]["name"] == "Not Today"
    assert trait["passive"] is None


def test_reveal_splits_cards_into_pages(tmp_path: Path):
    settings = CardsSettings.model_validate(
        defaults(tmp_path).model_dump() | {"reveal": {"cards_per_page": 2, "page_ms": 1000}}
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
        "weapon": {
            "weapon_type": first_card.weapon_type,
            "action_type": first_card.action_type,
            "damage": first_card.damage,
            "accuracy": first_card.accuracy,
            "cycle_time": first_card.cycle_time,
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
        config: str = "",
        *,
        page_url: str | None = "http://localhost:8092/f/cards/",
    ) -> None:
        self.ctx = context(tmp_path, config, page_url=page_url)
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


async def test_inventory_command_posts_player_page_link(harness: Harness):
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m-1")

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, manage your cards here: http://localhost:8092/f/cards/"
    assert message.reply_to_message_id == "m-1"


async def test_inventory_command_uses_configured_url_and_text(tmp_path: Path):
    harness = Harness(
        tmp_path,
        '[settings]\nplayer_page_url = "https://example.test/cards"\n'
        '[settings.texts]\nplayer_page = "{viewer}: {url}"\n',
    )
    await harness.trigger("show_collection", source="chat_command")
    await harness.ctx.close()

    assert [m.text for m in harness.of(SendChatMessage)] == ["Alice: https://example.test/cards"]


async def test_inventory_command_uses_page_url_from_context(tmp_path: Path):
    harness = Harness(tmp_path, page_url="http://localhost:9999/f/cards/")
    await harness.trigger("show_collection", source="chat_command")
    await harness.ctx.close()

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, manage your cards here: http://localhost:9999/f/cards/"


async def test_inventory_command_sends_configured_message_when_url_unavailable(tmp_path: Path):
    harness = Harness(tmp_path, page_url=None)
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m-1")
    await harness.ctx.close()

    [message] = harness.of(SendChatMessage)
    assert message.text == "Alice, the player page is not running right now."
    assert message.reply_to_message_id == "m-1"


async def test_inventory_command_unavailable_message_is_configurable(tmp_path: Path):
    harness = Harness(
        tmp_path,
        '[settings.texts]\nplayer_page_unavailable = "{viewer}: no page"\n',
        page_url=None,
    )
    await harness.trigger("show_collection", source="chat_command")
    await harness.ctx.close()

    assert [m.text for m in harness.of(SendChatMessage)] == ["Alice: no page"]


async def test_collection_and_loadout_survive_a_restart(tmp_path: Path):
    first = Harness(tmp_path)
    for _ in range(3):
        await first.trigger("open_pack", source="dev", args={"pack": "armory"})
    await first.ctx.close()

    second = Harness(tmp_path)  # a restart: new context, same database file
    await second.trigger("show_collection", source="chat_command", chat_message_id="m-1")
    await second.trigger("show_loadout", source="chat_command", chat_message_id="m-2")
    await second.ctx.close()

    link, loadout = second.of(SendChatMessage)
    assert link.text == "Alice, manage your cards here: http://localhost:8092/f/cards/"
    assert link.reply_to_message_id == "m-1"
    assert loadout.text.startswith("Alice plays Gunslinger: Weapons: ")
    assert "| Traits: - | Burn traits: - | Universal: " in loadout.text  # armory: weapons only
    assert loadout.reply_to_message_id == "m-2"


# --- Chat texts ----------------------------------------------------------------------


def test_player_page_text_is_formatted():
    text = format_player_page(
        ChatTexts(player_page="{viewer} -> {url}"), "Alice", "https://example.test"
    )
    assert text == "Alice -> https://example.test"


async def test_new_player_gets_starter_cards_once(tmp_path: Path):
    config = """
[settings]
starter_cards = { pocket_pistol = 2, quick_hand = 1 }
"""
    first = Harness(tmp_path, config)
    await first.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await first.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await first.ctx.close()

    _link, loadout = first.of(SendChatMessage)
    assert "Pocket Pistol" in loadout.text
    assert "Quick Hand" in loadout.text
    assert first.rows("SELECT card_id, count FROM inventory ORDER BY card_id") == [
        ("pocket_pistol", 2),
        ("quick_hand", 1),
    ]

    # Existing player is not granted again (and not duplicated on next sighting).
    second = Harness(tmp_path, config)
    await second.trigger("show_loadout", source="chat_command", chat_message_id="m3")
    await second.ctx.close()
    [loadout2] = second.of(SendChatMessage)
    assert loadout2.text == loadout.text
    assert second.rows("SELECT card_id, count FROM inventory ORDER BY card_id") == [
        ("pocket_pistol", 2),
        ("quick_hand", 1),
    ]


async def test_existing_player_does_not_get_newly_configured_starters(tmp_path: Path):
    before = Harness(tmp_path)
    await before.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await before.ctx.close()
    assert before.rows("SELECT * FROM inventory") == []

    after = Harness(tmp_path, "[settings]\nstarter_cards = { pocket_pistol = 1 }\n")
    await after.trigger("show_collection", source="chat_command", chat_message_id="m2")
    await after.ctx.close()
    assert after.rows("SELECT * FROM inventory") == []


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
    _link, loadout = harness.of(SendChatMessage)
    assert harness.rows("SELECT card_id, count FROM inventory") == [("pocket_pistol", 1)]
    assert "Weapons: -" in loadout.text


async def test_a_starter_character_is_owned_but_not_equipped(tmp_path: Path):
    harness = Harness(tmp_path, "[settings]\nstarter_cards = { sharpshooter = 1 }\n")
    await harness.trigger("show_collection", source="chat_command", chat_message_id="m1")
    await harness.trigger("show_loadout", source="chat_command", chat_message_id="m2")
    await harness.ctx.close()
    _link, loadout = harness.of(SendChatMessage)
    assert harness.rows("SELECT card_id, count FROM inventory") == [("sharpshooter", 1)]
    # Owning it makes it playable; the player still plays the default until they switch.
    assert loadout.text.startswith("Alice plays Gunslinger:")
    assert "Sharpshooter" not in loadout.text
