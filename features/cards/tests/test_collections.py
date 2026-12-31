"""Collections: the file format, merging, the folder, and starting with any or none of them."""

import io
import re
import sqlite3
import stat
import tomllib
import zipfile
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import JsonValue, ValidationError

import tg_feature_cards
from tg_contracts import (
    ActionTriggered,
    CompleteRedemption,
    FeatureSettingsReported,
    FeatureSettingsSaved,
    Message,
    SendChatMessage,
    TriggerSpec,
    Viewer,
)
from tg_feature_cards import CardsGame, CardsSettings, feature, store
from tg_feature_cards.collections.api import collections_router
from tg_feature_cards.collections.library import (
    Assembled,
    CollectionLibrary,
    assemble,
    load_enabled,
)
from tg_feature_cards.collections.sharing import (
    CollectionLimits,
    RefusedError,
    collection_toml,
    pack,
    unpack,
    used_images,
)
from tg_feature_cards.collections.upgrade import upgrade
from tg_feature_cards.domain import Collection
from tg_feature_cards.domain.collections import merge
from tg_feature_cards.domain.rules import STATS, TARGETS, TRIGGERS
from tg_runtime import (
    Admin,
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureStorage,
    InMemoryBus,
    LoadedFeature,
    NoReplyError,
)

ALICE = Viewer(id="1", login="alice", display_name="Alice")
HERO: dict[str, Any] = {
    "id": "hero",
    "name": "Hero",
    "kind": "character",
    "rarity": "common",
    "stats": {"max_health": 100, "accuracy": 80, "crit_chance": 10, "action_rate": 1},
    "slots": [{"id": "passives", "name": "Passives", "amount": 1, "kinds": ["passive"]}],
}
LUCK: dict[str, Any] = {"id": "luck", "name": "Luck", "kind": "passive", "rarity": "common"}
PACK: dict[str, Any] = {
    "id": "all",
    "name": "Everything",
    "amounts": {"1": 1},
    "rarities": {"common": 1},
}


def rarities(*keys: str, color: str = "#111111") -> dict[str, Any]:
    return {key: {"name": key.title(), "color": color} for key in keys}


def collection(**fields: Any) -> Collection:
    content = {"name": "Test", "rarities": rarities("common"), "cards": [HERO, LUCK]}
    return Collection.model_validate(content | {"packs": [PACK]} | fields)


def load(tmp_path: Path, config: str = "") -> LoadedFeature[CardsSettings]:
    folder = tmp_path / "config" / "features"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "cards.toml").write_text(config, encoding="utf-8")
    return feature.load(ConfigStore(tmp_path / "config", environ={}), data_dir=tmp_path / "data")


def assembled(loaded: LoadedFeature[CardsSettings]) -> Assembled:
    library = CollectionLibrary(loaded.files_dir)
    enabled = load_enabled(library, loaded.settings.collections)
    return assemble(loaded.settings, loaded.triggers("open_pack"), enabled)


def game(loaded: LoadedFeature[CardsSettings]) -> CardsGame:
    found = assembled(loaded).game
    assert found is not None
    return found


@pytest.fixture
def library(tmp_path: Path) -> CollectionLibrary:
    return CollectionLibrary(tmp_path / "data" / "cards")


# --- The file ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"cards": [HERO, HERO]}, "card ids must be unique: hero"),
        ({"cards": [LUCK | {"rarity": "epic"}], "packs": []}, "unknown rarity 'epic'"),
        ({"cards": [LUCK | {"id": "other/luck"}], "packs": []}, "must not contain '/'"),
        ({"cards": [LUCK | {"image": "../secret.png"}], "packs": []}, "inside the collection"),
        ({"cards": [LUCK | {"image": "C:/secret.png"}], "packs": []}, "inside the collection"),
        ({"packs": [PACK | {"cards": ["nope"]}]}, "lists unknown cards: nope"),
        ({"typo": 1}, "Extra inputs"),
    ],
)
def test_a_collection_must_be_consistent_by_itself(change: dict[str, Any], problem: str):
    with pytest.raises(ValidationError, match=problem):
        collection(**change)


def test_an_empty_collection_is_valid():
    assert Collection(name="New").cards == ()


def test_saving_writes_only_what_was_set_and_reads_back_the_same(library: CollectionLibrary):
    original = collection(author="Ann")
    library.save("mine", original)
    assert library.load("mine") == original
    text = library.file("mine").read_text(encoding="utf-8")
    assert 'kind = "passive"' in text
    assert "weight" not in text
    assert [f.name for f in library.folder("mine").iterdir()] == ["collection.toml"]


OLD_FORMAT = """
name = "Old"
weapon_types = ["bow"]
action_types = ["single"]
rarities = { common = { name = "Common", color = "#111111" } }

[[cards]]
id = "hero"
name = "Hero"
kind = "character"
rarity = "common"
stats = { max_health = 100, accuracy = 80, crit_chance = 10, action_rate = 1 }
slots = [{ id = "traits", name = "Traits", amount = 1, kinds = ["trait", "burn_trait"] }]

[[cards]]
id = "bow"
name = "Bow"
kind = "weapon"
rarity = "common"
weapon_type = "bow"
action_type = "single"
damage = 1
accuracy = 1
cycle_time = 1
reload_time = 1
max_loaded_ammo = 1
crit_multiplier = 1
passive = { name = "P", rules = [{ on = "hit", action_types = ["single"], effects = [{ type = "modify", stat = "damage", add = 1, action_types = ["single"] }] }] }

[[cards]]
id = "luck"
name = "Luck"
kind = "burn_trait"
rarity = "common"
rules = [{ on = "hit", action_types = ["single"], effects = [{ type = "modify", stat = "damage", add = 1, action_types = ["single"] }] }]

[[packs]]
id = "tricks"
name = "Tricks"
amounts = { 1 = 1 }
rarities = { common = 1 }
kinds = ["trait", "burn_trait"]
"""  # noqa: E501


def test_the_old_format_is_read_and_saved_with_the_new_names(library: CollectionLibrary):
    file = library.file("old")
    file.parent.mkdir(parents=True)
    file.write_text(OLD_FORMAT, encoding="utf-8")
    old = library.load("old")
    assert [card.kind for card in old.cards] == ["character", "weapon", "consumable"]
    assert file.read_text(encoding="utf-8") == OLD_FORMAT, "reading changes nothing"

    library.save("old", old)
    text = file.read_text(encoding="utf-8")
    assert not re.search(r"action_type|kind.*trait", text)
    assert text.count("fire_modes") == 5
    assert library.load("old") == old


def test_an_upgrade_leaves_alone_what_it_does_not_know():
    odd: dict[str, Any] = {
        "cards": [3, {"kind": 5, "slots": "x", "rules": [1], "passive": 2}],
        "packs": "none",
        "rarities": {"action_type": {}},
    }
    assert upgrade(odd) == odd
    both = {"action_types": ["old"], "fire_modes": ["new"]}
    assert upgrade(both) == {"fire_modes": ["new"]}


def test_only_folders_with_a_collection_file_count(library: CollectionLibrary):
    assert library.ids() == []
    library.save("mine", collection())
    assert library.root is not None
    (library.root / "empty").mkdir()
    (library.root / "Not An Id").mkdir()
    assert library.ids() == ["mine"]
    with pytest.raises(ConfigError, match="not a collection id"):
        library.folder("../elsewhere")


# --- Merging -----------------------------------------------------------------------------


def test_the_same_short_id_works_in_two_collections():
    merged = merge({"a": collection(), "b": collection()})
    assert [card.id for card in merged["cards"]] == ["a/hero", "a/luck", "b/hero", "b/luck"]
    first, second = merged["packs"]
    assert [first.id, second.id] == ["a/all", "b/all"]
    assert [c.id for c in first.eligible(merged["cards"], "common")] == ["a/hero", "a/luck"]


def test_images_and_whitelists_follow_the_collection():
    luck = LUCK | {"image": "images/luck.png"}
    merged = merge({"a": collection(cards=[HERO, luck], packs=[PACK | {"cards": ["luck"]}])})
    assert merged["cards"][1].image == "collections/a/images/luck.png"
    assert merged["cards"][0].image is None
    assert merged["packs"][0].cards == ("a/luck",)


SPRITE = {"head": "images/head.png", "hat": "images/hat.png"}
SWORD: dict[str, Any] = {
    "id": "sword",
    "name": "Sword",
    "kind": "action",
    "rarity": "common",
    "cycle_time": 1,
    "effects": [{"type": "heal", "amount": 1}],
    "held_image": "images/sword.png",
}


def test_sprites_are_images_of_the_collection():
    made = collection(cards=[HERO | {"sprite": SPRITE}, SWORD, LUCK])
    assert used_images(made) == ["images/head.png", "images/hat.png", "images/sword.png"]
    hero, sword, _ = merge({"a": made})["cards"]
    assert hero.sprite.model_dump() == {
        "head": "collections/a/images/head.png",
        "hand": None,
        "hat": "collections/a/images/hat.png",
    }
    assert sword.held_image == "collections/a/images/sword.png"
    for card in (HERO | {"sprite": {"hat": "../hat.png"}}, SWORD | {"held_image": "C:/x.png"}):
        with pytest.raises(ValidationError, match="inside the collection"):
            collection(cards=[HERO | {"id": "other"}, card])


def test_only_an_export_with_sprites_needs_the_new_version():
    def format_of(**parts: Any) -> int:
        with zipfile.ZipFile(io.BytesIO(pack("a", collection(**parts), {}))) as archive:
            return tomllib.loads(archive.read("export.toml").decode())["format"]

    assert format_of() == 2
    assert format_of(cards=[HERO | {"sprite": SPRITE}, LUCK]) == 3
    assert format_of(cards=[HERO, LUCK, SWORD]) == 3


def test_rarities_merge_into_one_order_and_the_first_definition_wins():
    merged = merge(
        {
            "a": collection(rarities=rarities("common", "rare", "legendary")),
            "b": collection(
                rarities=rarities("junk", "common", "uncommon", "rare", "epic", color="#222222")
            ),
        }
    )
    order = ["junk", "common", "uncommon", "rare", "epic", "legendary"]
    assert list(merged["rarities"]) == order
    assert merged["rarities"]["rare"].color == "#111111"


# --- Settings that refer to collections ----------------------------------------------------


def test_the_enabled_collections_make_the_game(tmp_path: Path, library: CollectionLibrary):
    library.save("a", collection())
    library.save("b", collection())
    library.save("off", collection())
    found = game(load(tmp_path, '[settings]\ncollections = ["b", "a"]\n'))
    assert [c.id for c in found.characters] == ["b/hero", "a/hero"]
    assert found.default_character == "b/hero", "the first character, unless one is set"

    config = '[settings]\ncollections = ["b", "a"]\ndefault_character = "a/hero"\n'
    assert game(load(tmp_path, config)).default_character == "a/hero"


def test_a_broken_collection_is_reported_with_its_file_and_key(
    tmp_path: Path, library: CollectionLibrary
):
    library.save("a", collection())
    file = library.file("a")
    file.write_text(file.read_text("utf-8").replace('"#111111"', '"red"'), encoding="utf-8")
    with pytest.raises(ConfigError, match=r"a[\\/]collection\.toml(.|\n)*rarities\.common\.color"):
        load(tmp_path, '[settings]\ncollections = ["a"]\n')


TRIGGER = '[[actions.open_pack.triggers]]\nkind = "chat_command"\ncommand = "o"\nargs = {{ {} }}\n'


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        ('default_character = "a/nope"\n', "settings.default_character is 'a/nope'"),
        ('default_character = "a/luck"\n', "It has: a/hero"),
        ('default_character = "hero"\n', "must be '<collection>/<id>'"),
        ('starter_cards = { "a/nope" = 1 }\n', "settings.starter_cards"),
        (TRIGGER.format('pack = "a/nope"'), r"open_pack\.triggers\.0\.args\.pack is 'a/nope'"),
        (TRIGGER.format(""), r"open_pack\.triggers\.0\.args\.pack is missing"),
    ],
)
def test_unknown_ids_in_an_enabled_collection_are_errors(
    tmp_path: Path, library: CollectionLibrary, config: str, problem: str
):
    library.save("a", collection())
    with pytest.raises(ConfigError, match=problem):
        load(tmp_path, f'[settings]\ncollections = ["a"]\n{config}')


def test_references_to_a_missing_collection_are_only_warnings(
    tmp_path: Path, library: CollectionLibrary
):
    library.save("a", collection())
    found = assembled(
        load(
            tmp_path,
            '[settings]\ncollections = ["a", "gone"]\ndefault_character = "gone/hero"\n'
            'starter_cards = { "gone/luck" = 1, "a/luck" = 1 }\n'
            + TRIGGER.format('pack = "gone/all"'),
        )
    )
    assert found.game is not None
    assert found.game.default_character == "a/hero"
    assert found.game.starter_cards == {"a/luck": 1}
    assert len(found.warnings) == 4
    assert all("gone" in warning for warning in found.warnings)


def test_a_card_list_in_the_settings_says_where_it_belongs(tmp_path: Path):
    with pytest.raises(ConfigError, match="#moving-an-old-card-list"):
        load(tmp_path, '[[settings.cards]]\nid = "colt"\n')


# --- Without any cards -------------------------------------------------------------------


@pytest.mark.parametrize("config", ["", '[settings]\ncollections = ["gone"]\n'])
async def test_without_cards_every_action_answers_and_refunds(tmp_path: Path, config: str):
    bus = InMemoryBus()
    seen: list[Message] = []

    async def record(message: Message) -> None:
        seen.append(message)

    bus.subscribe(CompleteRedemption, record)
    bus.subscribe(SendChatMessage, record)
    loaded = load(tmp_path, config)
    ctx = FeatureContext(loaded, bus, data_dir=tmp_path / "data")
    feature.setup(ctx)
    try:
        assert ctx.handlers.keys() == loaded.enabled_actions.keys()
        for key, handler in ctx.handlers.items():
            await handler(
                ActionTriggered(action=key, viewer=ALICE, source="dev", chat_message_id="m")
            )
            await handler(
                ActionTriggered(action=key, viewer=ALICE, source="dev", redemption_id="r")
            )
    finally:
        await ctx.close()
    replies = [m for m in seen if isinstance(m, SendChatMessage)]
    refunds = [m for m in seen if isinstance(m, CompleteRedemption)]
    assert len(replies) == len(refunds) == len(ctx.handlers)
    assert {m.text for m in replies} == {"The card game isn't set up yet."}
    assert {m.outcome for m in refunds} == {"canceled"}
    assert ctx.admin_contribution is not None
    assert [page.key for page in ctx.admin_contribution.pages] == ["catalog"]


# --- Data stored before there were collections -----------------------------------------------


def fill_old_database(db: sqlite3.Connection) -> None:
    db.executescript("""
        INSERT INTO players VALUES ('1', 'alice', 'Alice', 'hero'), ('2', 'bob', 'Bob', NULL);
        INSERT INTO inventory VALUES ('1', 'hero', 1), ('1', 'luck', 3), ('1', 'ancient', 2);
        INSERT INTO loadouts VALUES ('1', 'hero', 'passives', 0, 'luck');
        INSERT INTO duels VALUES (1, '2026-01-01', 1, '1', '2', 'hero', 'ancient', '1', 5);
    """)


async def test_old_ids_get_their_collection_once(tmp_path: Path):
    path = tmp_path / "cards.sqlite3"
    old = FeatureStorage(path, store.MIGRATIONS)
    await old.run(fill_old_database)
    await old.close()

    def everything(db: sqlite3.Connection) -> list[Any]:
        return [
            db.execute(sql).fetchall()
            for sql in (
                "SELECT card_id, count FROM inventory ORDER BY card_id",
                "SELECT character, slot, position, card_id FROM loadouts",
                "SELECT character FROM players ORDER BY id",
                "SELECT character_a, character_b, winner FROM duels",
            )
        ]

    expected = [
        [("a/hero", 1), ("a/luck", 3), ("ancient", 2)],  # not in any collection: kept as it is
        [("a/hero", "passives", 0, "a/luck")],
        [("a/hero",), (None,)],
        [("a/hero", "ancient", "1")],
    ]
    # Opened twice; the second time a new collection happens to have the leftover id.
    for ids in (["a/hero", "a/luck", "b/luck"], ["b/ancient", "a/hero"]):

        def adopt(db: sqlite3.Connection, ids: list[str] = ids) -> None:
            store.adopt_ids(db, ids)

        storage = FeatureStorage(path, store.MIGRATIONS, prepare=adopt)
        assert await storage.run(everything) == expected
        await storage.close()

    backup = sqlite3.connect(tmp_path / "cards.sqlite3.before-collections")
    try:
        assert everything(backup)[0] == [("ancient", 2), ("hero", 1), ("luck", 3)]
    finally:
        backup.close()


# --- The Card catalog page's API -------------------------------------------------------------


class FakeManager:
    """Stands in for the manager answering ``ctx.read_settings`` / ``ctx.save_settings``."""

    def __init__(self, loaded: LoadedFeature[CardsSettings]) -> None:
        self.saved: dict[str, JsonValue] = loaded.settings.model_dump(mode="json")
        self.triggers = loaded.triggers("open_pack")
        self.present = True
        self.refuses = False
        self.locked: tuple[tuple[str, ...], ...] = ()

    async def read_settings(self) -> FeatureSettingsReported:
        if not self.present:
            raise NoReplyError("nobody")
        return FeatureSettingsReported.model_validate(
            {
                "request_id": ID,
                "feature": "cards",
                "settings": self.saved,
                "version": "v1",
                "locked": self.locked,
                "triggers": {"open_pack": self.triggers},
            }
        )

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved:
        assert version == "v1"
        if not self.refuses:
            self.saved = dict(settings)
        outcome = "invalid" if self.refuses else "saved"
        return FeatureSettingsSaved.model_validate(
            {"request_id": ID, "feature": "cards", "outcome": outcome, "message": "no way"}
        )

    async def save_triggers(
        self, action: str, triggers: Sequence[TriggerSpec], *, version: str
    ) -> FeatureSettingsSaved:
        raise NotImplementedError  # see test_rewards.py


ID = "00000000-0000-0000-0000-000000000000"
URL = "/admin/collections"


@pytest.fixture
def loaded(tmp_path: Path, library: CollectionLibrary) -> LoadedFeature[CardsSettings]:
    library.save("a", collection())
    config = '[settings]\ncollections = ["a"]\n' + TRIGGER.format('pack = "a/all"')
    return load(tmp_path, config)


@pytest.fixture
def manager(loaded: LoadedFeature[CardsSettings]) -> FakeManager:
    return FakeManager(loaded)


@pytest.fixture
async def client(
    tmp_path: Path,
    loaded: LoadedFeature[CardsSettings],
    library: CollectionLibrary,
    manager: FakeManager,
) -> AsyncGenerator[httpx2.AsyncClient]:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.viewer = Viewer(id="9", login="boss", display_name="Boss")
        request.state.admin = Admin(login=request.state.viewer.login, viewer=request.state.viewer)
        return await call_next(request)

    storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
    await storage.run(lambda db: store.upsert_player(db, ALICE))
    await storage.run(lambda db: store.add_cards(db, ALICE.id, ["a/luck", "a/luck", "b/luck"]))
    router = collections_router(
        library,
        loaded.settings,
        loaded.triggers("open_pack"),
        assembled(loaded).collections,
        storage,
        manager,
        set_up=True,
        ready=True,
    )
    app.include_router(router, prefix="/admin")
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await storage.close()


async def edit(client: httpx2.AsyncClient) -> dict[str, Any]:
    return (await client.get(f"{URL}/a")).json()


async def put(
    client: httpx2.AsyncClient, part: str, item: Mapping[str, Any], version: str | None
) -> dict[str, Any]:
    body = {"item": item, "version": version}
    answer = await client.put(f"{URL}/a/{part}", json=body)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def test_a_collection_to_edit(client: httpx2.AsyncClient):
    data = await edit(client)
    assert data["owned"] == {"luck": 2}
    assert data["enabled"] is True
    assert data["restart_needed"] is False
    assert data["assets"] == "/f/cards/assets/collections/a/"
    assert set(data["versions"]["cards"]) == {"hero", "luck"}
    assert set(data["default_images"]) == set(data["kind_names"])
    assert "hit" in data["rule_options"]["triggers"]


async def test_saving_each_part(client: httpx2.AsyncClient, library: CollectionLibrary):
    data = await edit(client)
    versions = data["versions"]
    card = LUCK | {"name": "Good Luck"}
    assert await put(client, "cards/luck", card, versions["cards"]["luck"]) == {
        "outcome": "saved",
        "message": "",
        "problems": [],
    }
    pack = PACK | {"name": "All of it"}
    assert (await put(client, "packs/all", pack, versions["packs"]["all"]))["outcome"] == "saved"
    details = {"name": "New name", "author": "Ann"}
    assert (await put(client, "details", details, versions["details"]))["outcome"] == "saved"
    lists = {
        "rarities": {
            "rare": {"name": "Rare", "color": "#222222"},
            **data["collection"]["rarities"],
        },
        "weapon_types": ["bow"],
        "fire_modes": [],
    }
    assert (await put(client, "rarities", lists, versions["rarities"]))["outcome"] == "saved"

    saved = library.load("a")
    assert [c.name for c in saved.cards] == ["Hero", "Good Luck"]
    assert saved.packs[0].name == "All of it"
    assert (saved.name, saved.author, saved.weapon_types) == ("New name", "Ann", ("bow",))
    assert list(saved.rarities) == ["rare", "common"]
    assert (await edit(client))["restart_needed"] is True


async def test_creating_and_deleting(client: httpx2.AsyncClient, library: CollectionLibrary):
    new = LUCK | {"id": "charm", "name": "Charm"}
    assert (await put(client, "cards/charm", new, None))["outcome"] == "saved"
    again = await put(client, "cards/charm", new, None)
    assert again["problems"] == [
        {"path": ["id"], "message": "There already is a card with this id"}
    ]
    version = (await edit(client))["versions"]["cards"]["charm"]
    renamed = await put(client, "cards/charm", new | {"id": "amulet"}, version)
    assert renamed["problems"] == [{"path": ["id"], "message": "The id of a card can't be changed"}]

    url = f"{URL}/a/cards/charm"
    assert (await client.delete(url, params={"version": "old"})).json()["outcome"] == "stale"
    assert (await client.delete(url, params={"version": version})).json()["outcome"] == "saved"
    assert [c.id for c in library.load("a").cards] == ["hero", "luck"]


async def test_two_admins_only_conflict_on_the_same_part(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    # Written by hand: saving rewrites the whole file (1 becomes 1.0), which must not count.
    file = library.file("a")
    text = file.read_text("utf-8")
    assert "max_health = 100.0" in text
    file.write_text("# mine\n" + text.replace("max_health = 100.0", "max_health = 100"), "utf-8")
    versions = (await edit(client))["versions"]

    luck = await put(client, "cards/luck", LUCK | {"name": "First"}, versions["cards"]["luck"])
    hero = await put(client, "cards/hero", HERO | {"name": "Second"}, versions["cards"]["hero"])
    late = await put(client, "cards/luck", LUCK | {"name": "Third"}, versions["cards"]["luck"])
    details = await put(client, "details", {"name": "New"}, versions["details"])
    assert [a["outcome"] for a in (luck, hero, late, details)] == [
        "saved",
        "saved",
        "stale",
        "saved",
    ]
    assert late["message"] == "Not saved: the card was changed or deleted meanwhile."
    assert (await put(client, "details", {"name": "Old"}, versions["details"]))["message"] == (
        "Not saved: the details were changed or deleted meanwhile."
    )
    assert [c.name for c in library.load("a").cards] == ["Second", "First"]


async def test_a_refused_change_names_what_it_breaks(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    before = library.version("a")
    data = await edit(client)
    versions = data["versions"]

    bad = await put(client, "cards/luck", LUCK | {"weight": 0}, versions["cards"]["luck"])
    assert bad["outcome"] == "invalid"
    assert bad["problems"][0]["path"] == ["weight"]
    rule = {"on": "hit", "effects": [{"type": "modify", "stat": "damage"}]}
    bad = await put(client, "cards/luck", LUCK | {"rules": [rule]}, versions["cards"]["luck"])
    assert bad["problems"][0]["path"][:4] == ["rules", 0, "effects", 0]

    lists: dict[str, Any] = {"rarities": {}, "weapon_types": [], "fire_modes": []}
    [problem] = (await put(client, "rarities", lists, versions["rarities"]))["problems"]
    assert problem["path"] == []
    assert "card 'hero' has unknown rarity 'common'" in problem["message"]
    assert "card 'luck' has unknown rarity 'common'" in problem["message"]
    assert "pack 'all' has unknown rarity 'common'" in problem["message"]

    # Valid by itself, but a command opens the pack.
    gone = await client.delete(f"{URL}/a/packs/all", params={"version": versions["packs"]["all"]})
    assert "the command !o opens the pack 'a/all'" in gone.json()["message"]
    assert library.version("a") == before
    assert (await client.put(f"{URL}/a/nonsense/x", json={})).status_code == 422
    body: dict[str, Any] = {"item": {}, "version": None}
    assert (await client.put(f"{URL}/b/cards/x", json=body)).status_code == 404


async def test_an_entry_without_an_id_is_never_dropped(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    file = library.file("a")
    file.write_text(file.read_text("utf-8").replace('id = "hero"\n', ""), "utf-8")
    broken = file.read_bytes()
    version = (await edit(client))["versions"]["cards"]["luck"]
    [problem] = (await put(client, "cards/luck", LUCK, version))["problems"]
    assert problem == {"path": [], "message": "card.1.id: Field required"}
    assert file.read_bytes() == broken


async def test_creating_a_collection_enables_it(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    created = await client.post(URL, json={"id": "mine", "name": "My cards"})
    assert created.status_code == 201
    assert manager.saved["collections"] == ["a", "mine"]
    assert list(library.load("mine").rarities) == ["common", "uncommon", "rare", "epic"]
    listed = (await client.get(URL)).json()["collections"]
    assert [(c["id"], c["enabled"], c["cards"]) for c in listed] == [
        ("a", True, 2),
        ("mine", True, 0),
    ]
    assert (await client.post(URL, json={"id": "mine", "name": "Again"})).status_code == 409
    assert (await client.post(URL, json={"id": "../up", "name": "Up"})).status_code == 422


async def test_a_collection_that_cannot_be_enabled_is_not_created(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    manager.refuses = True
    refused = await client.post(URL, json={"id": "mine", "name": "My cards"})
    assert refused.status_code == 409
    assert "no way" in refused.json()["detail"]
    manager.present = False
    assert (await client.post(URL, json={"id": "mine", "name": "Mine"})).status_code == 503
    assert library.ids() == ["a"]
    assert (await client.get(f"{URL}/mine")).status_code == 404


async def test_a_broken_collection_is_listed_and_can_be_repaired(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    file = library.file("a")
    file.write_text(file.read_text("utf-8").replace('"#111111"', '"red"'), encoding="utf-8")
    [listed] = (await client.get(URL)).json()["collections"]
    assert "rarities.common.color" in listed["error"]
    data = await edit(client)
    version = data["versions"]["cards"]["luck"]
    [problem] = (await put(client, "cards/luck", LUCK, version))["problems"]
    assert problem["path"] == ["rarities", "common", "color"], "another part is broken"
    lists: dict[str, Any] = {
        "rarities": {"common": {"name": "Common", "color": "#222222"}},
        "weapon_types": [],
        "fire_modes": [],
    }
    saved = await put(client, "rarities", lists, data["versions"]["rarities"])
    assert saved["outcome"] == "saved"


# --- Enable, disable, remove -------------------------------------------------------------------


async def test_disabling_and_enabling_again_gives_players_their_cards_back(
    client: httpx2.AsyncClient, tmp_path: Path, manager: FakeManager
):
    usage = (await client.get(f"{URL}/a")).json()["usage"]
    assert usage == {"owned": 2, "used_by": ["the command !o"], "needed": True}

    assert (await client.put(f"{URL}/a/enabled", json={"enabled": False})).status_code == 200
    assert manager.saved["collections"] == []
    [listed] = (await client.get(URL)).json()["collections"]
    assert (listed["enabled"], listed["restart_needed"]) == (False, True)
    assert assembled(load(tmp_path, TRIGGER.format('pack = "a/all"'))).game is None

    assert (await client.put(f"{URL}/a/enabled", json={"enabled": True})).status_code == 200
    data = (await client.get(f"{URL}/a")).json()
    assert (data["enabled"], data["restart_needed"], data["owned"]) == (True, False, {"luck": 2})


async def test_enabling_puts_a_collection_last(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    library.save("b", collection())
    await client.put(f"{URL}/b/enabled", json={"enabled": True})
    assert manager.saved["collections"] == ["a", "b"]
    await client.put(f"{URL}/a/enabled", json={"enabled": False})
    await client.put(f"{URL}/a/enabled", json={"enabled": True})
    assert manager.saved["collections"] == ["b", "a"]


async def test_a_refused_setting_changes_nothing(client: httpx2.AsyncClient, manager: FakeManager):
    manager.locked = (("collections",),)
    answer = await client.put(f"{URL}/a/enabled", json={"enabled": False})
    assert answer.status_code == 409
    assert "environment variable" in answer.json()["detail"]
    manager.locked = ()
    manager.refuses = True
    answer = await client.delete(f"{URL}/a")
    assert answer.status_code == 409
    assert "can't be disabled: no way" in answer.json()["detail"]
    assert (await client.get(f"{URL}/a")).json()["enabled"] is True


async def test_removing_keeps_the_folder_elsewhere(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    (library.folder("a") / "sketch.psd").write_bytes(b"my work")
    folder = Path((await client.delete(f"{URL}/a")).json()["folder"])
    assert manager.saved["collections"] == []
    assert library.ids() == []
    assert (folder / "sketch.psd").read_bytes() == b"my work"
    assert (folder / "collection.toml").is_file()
    assert (await client.delete(f"{URL}/a")).status_code == 404


async def test_a_broken_collection_can_be_disabled(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    library.file("a").write_text('nonsense = "yes"', encoding="utf-8")
    assert (await client.put(f"{URL}/a/enabled", json={"enabled": False})).status_code == 200
    assert manager.saved["collections"] == []


# --- Images ------------------------------------------------------------------------------------

PNG = b"\x89PNG\r\n\x1a\n" + bytes(16)
JPG = b"\xff\xd8\xff\xe0" + bytes(16)
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + bytes(8)


async def upload(client: httpx2.AsyncClient, name: str, content: bytes) -> httpx2.Response:
    return await client.post(f"{URL}/a/images", params={"name": name}, content=content)


async def test_uploading_images(client: httpx2.AsyncClient, library: CollectionLibrary):
    assert (await upload(client, "My Colt.PNG", PNG)).json() == {
        "image": "images/my_colt.png",
        "images": ["images/my_colt.png"],
    }
    # The same again is stored once, another one of that name gets its own.
    assert (await upload(client, "my_colt.png", PNG)).json()["image"] == "images/my_colt.png"
    other = await upload(client, "my_colt.png", PNG + b"2")
    assert other.json()["image"] == "images/my_colt_2.png"
    # What counts is the content, and no name leads out of the folder.
    assert (await upload(client, "../../up.png", JPG)).json()["image"] == "images/up.jpg"
    assert (await upload(client, "con.webp", WEBP)).json()["image"] == "images/image_con.webp"
    assert (await upload(client, "🤠.png", PNG)).json()["image"] == "images/image.png"
    assert (await client.get(f"{URL}/a")).json()["images"] == sorted(library.images("a"))


async def test_refused_uploads_say_why(client: httpx2.AsyncClient, library: CollectionLibrary):
    svg = await upload(client, "a.png", b"<svg onload='alert(1)'/>")
    assert (svg.status_code, svg.json()["detail"]) == (
        422,
        "Only PNG, JPG and WebP images are allowed",
    )
    big = await upload(client, "a.png", PNG + bytes(11 * 1024 * 1024))
    assert (big.status_code, big.json()["detail"]) == (413, "The file is bigger than 10 MB.")
    assert library.images("a") == {}


# --- Export and import --------------------------------------------------------------------------


def zipped(files: Mapping[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            info = zipfile.ZipInfo("placeholder")
            info.filename = name  # as it is, also on Windows
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return buffer.getvalue()


def export_of(changed: Mapping[str, bytes | str] | None = None, **fields: Any) -> bytes:
    """An exported file with some files added or replaced."""
    content = collection_toml(collection(**fields))
    files = {"export.toml": 'format = 1\nid = "shared"\n', "collection.toml": content}
    return zipped(files | dict(changed or {}))


async def look(client: httpx2.AsyncClient, content: bytes, **params: str) -> Any:
    answer = await client.post("/admin/import/preview", params=params, content=content)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def install(client: httpx2.AsyncClient, content: bytes, **params: str) -> httpx2.Response:
    return await client.post("/admin/import", params=params, content=content)


def everything_in(folder: Path) -> dict[str, bytes]:
    files = (path for path in folder.rglob("*") if path.is_file())
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in files}


async def test_an_export_can_be_imported_and_played(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager, tmp_path: Path
):
    luck = LUCK | {"image": "images/luck.png"}
    hero = HERO | {"sprite": {"hat": "images/hat.png"}}
    library.save("a", collection(cards=[hero, luck], author="Ann", license="CC0"))
    images = library.folder("a") / "images"
    images.mkdir()
    (images / "luck.png").write_bytes(PNG)
    (images / "hat.png").write_bytes(PNG)
    (images / "unused.png").write_bytes(PNG)
    (library.folder("a") / "notes.txt").write_text("private", encoding="utf-8")

    assert (await client.get(f"{URL}/a/export/check")).json() == {"warnings": []}
    exported = await client.get(f"{URL}/a/export")
    assert 'filename="a.zip"' in exported.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(exported.content)) as archive:
        files = ["collection.toml", "export.toml", "images/hat.png", "images/luck.png"]
        assert sorted(archive.namelist()) == files
        texts = archive.read("collection.toml") + archive.read("export.toml")
    assert b"command" not in texts, "no rewards or commands"

    preview = await look(client, exported.content, id="b")
    assert (preview["name"], preview["author"], preview["exists"]) == ("Test", "Ann", False)
    assert preview["cards"] == {"Character": 1, "Passive": 1}
    assert preview["packs"] == ["Everything"]
    assert preview["images"][0]["url"].startswith("data:image/png;base64,")
    assert (preview["warnings"], preview["problems"]) == ([], [])
    assert library.ids() == ["a"], "a preview installs nothing"

    done = await install(client, exported.content, id="b")
    assert (done.status_code, done.json()) == (201, {"id": "b", "enabled": True, "replaced": None})
    assert manager.saved["collections"] == ["a", "b"]
    assert library.load("b") == library.load("a")
    played = game(load(tmp_path, '[settings]\ncollections = ["b"]\n'))
    assert played.card_by_id["b/luck"].image == "collections/b/images/luck.png"


async def test_an_export_of_an_older_version_is_converted(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("export.toml", 'format = 1\nid = "old"\n')
        archive.writestr("collection.toml", OLD_FORMAT)
    assert (await install(client, file.getvalue(), id="old")).status_code == 201
    assert [card.kind for card in library.load("old").cards] == [
        "character",
        "weapon",
        "consumable",
    ]


async def test_the_export_points_out_what_is_missing(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    pack = PACK | {"image": "images/none.png"}
    cards = [HERO | {"image": "hero.svg"}, LUCK | {"image": "images/fake.png"}]
    library.save("a", collection(cards=cards, packs=[pack]))
    (library.folder("a") / "hero.svg").write_text("<svg/>", encoding="utf-8")
    (library.folder("a") / "images").mkdir()
    (library.folder("a") / "images" / "fake.png").write_text("text", encoding="utf-8")
    warnings = (await client.get(f"{URL}/a/export/check")).json()["warnings"]
    for expected in ("No author", "No license", "hero.svg: only PNG", "fake.png: the content"):
        assert any(expected in warning for warning in warnings)
    assert any("none.png: there is no such file" in warning for warning in warnings)

    exported = (await client.get(f"{URL}/a/export")).content
    preview = await look(client, exported, id="b")
    assert preview["image_count"] == 0
    assert len(preview["warnings"]) == 3


async def test_updating_keeps_what_players_own(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    (library.folder("a") / "sketch.psd").write_bytes(b"my work")
    newer = [HERO | {"name": "Heroine"}, {**LUCK, "id": "skill", "name": "Skill"}]
    content = export_of(cards=newer)

    preview = await look(client, content, id="a")
    assert preview["exists"] is True
    assert preview["changes"] == {
        "added": [{"id": "skill", "name": "Skill", "owned": 0}],
        "changed": [{"id": "hero", "name": "Heroine", "owned": 0}],
        "removed": [{"id": "luck", "name": "Luck", "owned": 2}],
    }

    unseen = await install(client, content, id="a")
    assert unseen.status_code == 409, "never replaced without having seen it"
    assert library.load("a") == collection()

    done = await install(client, content, id="a", expected=preview["version"])
    replaced = Path(done.json()["replaced"])
    assert library.load("a").cards[0].name == "Heroine"
    assert everything_in(replaced)["sketch.psd"] == b"my work"
    # The card is gone, the copies aren't; the old version brings it back.
    assert (await client.get(f"{URL}/a")).json()["owned"] == {"luck": 2}


async def test_an_import_that_does_not_fit_is_refused(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    before = everything_in(library.folder("a"))
    content = export_of(packs=[])  # a command opens a/all
    preview = await look(client, content, id="a")
    assert "the command !o opens the pack 'a/all'" in preview["problems"][0]
    refused = await install(client, content, id="a", expected=preview["version"])
    assert refused.status_code == 422

    manager.refuses = True
    assert (await install(client, export_of(), id="b")).status_code == 409
    assert (await install(client, export_of(), id="../b")).status_code == 422
    assert library.ids() == ["a"]
    assert everything_in(library.folder("a")) == before
    assert library.files_dir is not None
    assert not list((library.files_dir / "staging").iterdir()), "nothing is left behind"


async def test_a_failing_replacement_puts_the_old_one_back(
    client: httpx2.AsyncClient, library: CollectionLibrary, monkeypatch: pytest.MonkeyPatch
):
    before = everything_in(library.folder("a"))
    rename = Path.rename

    def fail_for_staged(self: Path, target: Path) -> Path:
        if self.parent.name == "staging":
            raise PermissionError("in use")
        return rename(self, target)

    monkeypatch.setattr(Path, "rename", fail_for_staged)
    answer = await install(client, export_of(), id="a", expected=library.version("a"))
    assert answer.status_code == 409
    assert "Nothing was changed" in answer.json()["detail"]
    assert everything_in(library.folder("a")) == before


async def test_importing_without_enabling(
    client: httpx2.AsyncClient, library: CollectionLibrary, manager: FakeManager
):
    done = await install(client, export_of(), id="shared", enable="false")
    assert done.json()["enabled"] is False
    assert manager.saved["collections"] == ["a"]
    assert library.ids() == ["a", "shared"]


HUGE = PACK | {"amounts": {"1000000000": 1}}


@pytest.mark.parametrize(
    ("content", "problem"),
    [
        (b"not a zip", "not a readable zip"),
        (export_of()[:-30], "not a readable zip"),
        (zipped({"readme.png": PNG}), "not an exported collection"),
        (export_of({"export.toml": 'format = 4\nid = "x"\n'}), "newer version"),
        (export_of({"export.toml": 'format = 1\nid = "../x"\n'}), "export.toml"),
        (export_of({"collection.toml": "name ="}), "not valid TOML"),
        (export_of({"collection.toml": b"\xff\xfe"}), "not valid TOML"),
        (export_of({"collection.toml": 'name = "X"\ntypo = 1\n'}), "typo"),
        (export_of({"collection.toml": 'name = "X"\nweird = inf\n'}), "weird"),
        (export_of({"../up.png": PNG}), "not an allowed file name"),
        (export_of({"/root.png": PNG}), "not an allowed file name"),
        (export_of({"C:/x.png": PNG}), "not an allowed file name"),
        (export_of({"images\\x.png": PNG}), "not an allowed file name"),
        (export_of({"images/con.png": PNG}), "not an allowed file name"),
        (export_of({"images/A.png": PNG, "images/a.png": PNG}), "twice"),
        (export_of({"images/x.svg": "<svg/>"}), "only PNG, JPG and WebP"),
        (export_of({"run.exe": b"MZ"}), "only PNG, JPG and WebP"),
        (export_of({"images/x.png": "<html>"}), "not a PNG image"),
        (export_of({"images/x.jpg": PNG}), "not a JPG image"),
        (export_of({"images/x.png": PNG + bytes(11 * 1024 * 1024)}), "bigger than 10 MB"),
        (export_of(packs=[HUGE]), "1000000000 cards at once"),
    ],
)
async def test_bad_files_are_refused(
    client: httpx2.AsyncClient, library: CollectionLibrary, content: bytes, problem: str
):
    for path, params in (("/admin/import/preview", {}), ("/admin/import", {"id": "shared"})):
        answer = await client.post(path, params=params, content=content)
        assert answer.status_code == 422
        assert problem in answer.json()["detail"]
    assert library.ids() == ["a"]


def test_links_in_a_file_are_refused():
    buffer = io.BytesIO(export_of())
    with zipfile.ZipFile(buffer, "a") as archive:
        link = zipfile.ZipInfo("images/link.png")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "/etc/passwd")
    with pytest.raises(RefusedError, match="is a link"):
        unpack(buffer.getvalue(), CollectionLimits())


@pytest.mark.parametrize(
    ("limits", "problem"),
    [
        ({"max_packed_mb": 0.0001}, "The file is bigger"),
        ({"max_unpacked_mb": 0.0002}, "Unpacked, it is bigger"),
        ({"max_files": 1}, "more than 1 files"),
    ],
)
def test_import_limits_are_configurable(limits: dict[str, float], problem: str):
    images = {f"images/{i}.png": PNG + bytes(200) for i in range(4)}
    content = export_of(images)
    assert len(unpack(content, CollectionLimits()).images) == 4
    with pytest.raises(RefusedError, match=problem):
        unpack(content, CollectionLimits.model_validate(limits))


def test_numbers_must_be_finite():
    with pytest.raises(ValidationError, match="finite"):
        collection(cards=[HERO, LUCK | {"weight": float("inf")}])


def test_the_rule_builder_has_a_text_for_everything_a_rule_can_name():
    page = (Path(tg_feature_cards.__file__).parent / "pages/catalog/rules.js").read_text("utf-8")
    for table, keys in (("TRIGGERS", TRIGGERS), ("STATS", STATS), ("TARGETS", TARGETS)):
        [texts] = re.findall(rf"const {table} = \{{(.*?)\}};", page, re.S)
        assert re.findall(r"(\w+): \"", texts) == list(keys)


def test_another_collections_rarity_does_not_free_a_card():
    """``a`` is first, so its idea of "epic" is the shown one, but not for the cards of ``b``."""
    epic = {"epic": {"name": "Epic", "color": "#111111"}}
    locked = {"epic": epic["epic"] | {"availability": "unobtainable"}}
    merged = merge(
        {
            "a": collection(rarities=rarities("common") | epic),
            "b": collection(
                rarities=rarities("common") | locked, cards=[HERO, LUCK | {"rarity": "epic"}]
            ),
        }
    )
    card = next(c for c in merged["cards"] if c.id == "b/luck")
    assert card.availability == "unobtainable"


def test_restrictions_are_part_of_the_file(library: CollectionLibrary):
    hero = HERO | {"availability": "trophy"}
    library.save("a", collection(cards=[HERO, hero | {"id": "statue"}]))
    assert [c.availability for c in library.load("a").cards] == [None, "trophy"]


def test_without_a_playable_character_the_game_is_not_set_up(
    tmp_path: Path, library: CollectionLibrary
):
    library.save("a", collection(cards=[HERO | {"kind": "boss"}, LUCK]))
    found = assembled(load(tmp_path, '[settings]\ncollections = ["a"]\n'))
    assert found.game is None
    assert any("character players can play" in warning for warning in found.warnings)
    library.save("a", collection(cards=[HERO | {"id": "x", "availability": "trophy"}, HERO]))
    assert game(load(tmp_path, '[settings]\ncollections = ["a"]\n')).default_character == "a/hero"
