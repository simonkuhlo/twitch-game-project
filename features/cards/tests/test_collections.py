"""Collections: the file format, merging, the folder, and starting with any or none of them."""

import sqlite3
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import JsonValue, ValidationError

from tg_contracts import (
    ActionTriggered,
    CompleteRedemption,
    FeatureSettingsReported,
    FeatureSettingsSaved,
    Message,
    SendChatMessage,
    Viewer,
)
from tg_feature_cards import CardsGame, CardsSettings, feature, store
from tg_feature_cards.collections_api import collections_router
from tg_feature_cards.domain import Collection
from tg_feature_cards.domain.collections import merge
from tg_feature_cards.library import Assembled, CollectionLibrary, assemble, load_enabled
from tg_runtime import (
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
    "slots": [{"id": "traits", "name": "Traits", "amount": 1, "kinds": ["trait"]}],
}
LUCK: dict[str, Any] = {"id": "luck", "name": "Luck", "kind": "trait", "rarity": "common"}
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
    assert 'kind = "trait"' in text
    assert "weight" not in text
    assert [f.name for f in library.folder("mine").iterdir()] == ["collection.toml"]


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
    with pytest.raises(ConfigError, match="Moving an old card list"):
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
    assert [tool.key for tool in ctx.admin_contribution.tools] == ["catalog"]


# --- Data stored before there were collections -----------------------------------------------


def fill_old_database(db: sqlite3.Connection) -> None:
    db.executescript("""
        INSERT INTO players VALUES ('1', 'alice', 'Alice', 'hero'), ('2', 'bob', 'Bob', NULL);
        INSERT INTO inventory VALUES ('1', 'hero', 1), ('1', 'luck', 3), ('1', 'ancient', 2);
        INSERT INTO loadouts VALUES ('1', 'hero', 'traits', 0, 'luck');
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
        [("a/hero", "traits", 0, "a/luck")],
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

    def __init__(self, settings: CardsSettings) -> None:
        self.saved: dict[str, JsonValue] = settings.model_dump(mode="json")
        self.present = True
        self.refuses = False

    async def read_settings(self) -> FeatureSettingsReported:
        if not self.present:
            raise NoReplyError("nobody")
        return FeatureSettingsReported.model_validate(
            {"request_id": ID, "feature": "cards", "settings": self.saved, "version": "v1"}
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


ID = "00000000-0000-0000-0000-000000000000"
URL = "/admin/collections"


@pytest.fixture
def loaded(tmp_path: Path, library: CollectionLibrary) -> LoadedFeature[CardsSettings]:
    library.save("a", collection())
    config = '[settings]\ncollections = ["a"]\n' + TRIGGER.format('pack = "a/all"')
    return load(tmp_path, config)


@pytest.fixture
def manager(loaded: LoadedFeature[CardsSettings]) -> FakeManager:
    return FakeManager(loaded.settings)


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
        request.state.admin = True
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
    )
    app.include_router(router, prefix="/admin")
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    await storage.close()


async def test_editing_a_collection(client: httpx2.AsyncClient, library: CollectionLibrary):
    data = (await client.get(f"{URL}/a")).json()
    assert data["owned"] == {"luck": 2}
    assert data["enabled"] is True
    assert data["restart_needed"] is False
    assert data["assets"] == "/f/cards/assets/collections/a/"
    assert "cards" not in data["json_schema"]["properties"]
    assert "packs" in data["json_schema"]["properties"]

    edited = data["collection"]
    edited["author"] = "Ann"
    edited["cards"][1]["name"] = "Good Luck"
    body = {"collection": edited, "version": data["version"]}
    assert (await client.put(f"{URL}/a", json=body)).json()["outcome"] == "saved"
    assert library.load("a").author == "Ann"
    again = (await client.get(f"{URL}/a")).json()
    assert again["collection"] == edited
    assert again["restart_needed"] is True

    assert (await client.put(f"{URL}/a", json=body)).json()["outcome"] == "stale"


async def test_a_refused_edit_says_where_the_problem_is(
    client: httpx2.AsyncClient, library: CollectionLibrary
):
    before = library.version("a")
    data = (await client.get(f"{URL}/a")).json()

    async def put(**change: Any) -> Any:
        body = {"collection": data["collection"] | change, "version": data["version"]}
        return (await client.put(f"{URL}/a", json=body)).json()

    bad_card = await put(cards=[HERO, LUCK | {"weight": 0}])
    assert bad_card["outcome"] == "invalid"
    assert bad_card["problems"][0]["path"][:2] == ["cards", 1]
    assert "gives rarity" in (await put(cards=[], packs=[PACK]))["problems"][0]["message"]
    # Valid by itself, but a reward opens the pack.
    assert "triggers.0.args.pack" in (await put(packs=[]))["message"]
    assert library.version("a") == before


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
    data = (await client.get(f"{URL}/a")).json()
    data["collection"]["rarities"]["common"]["color"] = "#222222"
    body = {"collection": data["collection"], "version": data["version"]}
    assert (await client.put(f"{URL}/a", json=body)).json()["outcome"] == "saved"
