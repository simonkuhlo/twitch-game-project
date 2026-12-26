"""The player page's API, behind a stand-in for the web server that logs viewers in."""

from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI, Request, Response

from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.domain import Availability
from tg_feature_cards.player_api import player_router
from tg_runtime import FeatureStorage

type Restrict = Callable[[CardsGame, dict[str, Availability]], CardsGame]

ALICE = Viewer(id="1", login="alice", display_name="Alice")


@pytest.fixture
def settings(demo_game: CardsGame) -> CardsGame:
    return demo_game


@pytest.fixture
async def storage(tmp_path: Path) -> AsyncGenerator[FeatureStorage]:
    storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
    yield storage
    await storage.close()


@pytest.fixture
async def client(
    settings: CardsGame, storage: FeatureStorage
) -> AsyncGenerator[httpx2.AsyncClient]:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # What the game host's server does after checking the session cookie.
        request.state.viewer = ALICE if request.headers.get("x-viewer") == "alice" else None
        return await call_next(request)

    app.include_router(player_router(settings, storage), prefix="/api")
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport, base_url="http://test", headers={"x-viewer": "alice"}
    ) as client:
        yield client


async def give(storage: FeatureStorage, settings: CardsGame, *card_ids: str) -> None:
    cards = [settings.card_by_id[card_id] for card_id in card_ids]
    await storage.run(lambda db: store.receive_cards(db, settings, ALICE, cards, equip=False))


async def test_routes_need_a_viewer(client: httpx2.AsyncClient):
    response = await client.get("/api/player", headers={"x-viewer": ""})
    assert response.status_code == 401


async def test_a_new_player_has_only_the_default_character_and_no_cards(
    client: httpx2.AsyncClient, settings: CardsGame
):
    data = (await client.get("/api/player")).json()
    assert data["cards"] == []
    assert data["owned"] == {}
    assert data["active_character"] == settings.default_character
    assert [c["id"] for c in data["characters"]] == [settings.default_character]
    assert all(all(not ids for ids in lo.values()) for lo in data["loadouts"].values())


async def test_player_data_lists_owned_cards_rarest_first(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "pocket_pistol", "golden_revolver", "pocket_pistol")
    data = (await client.get("/api/player")).json()

    assert [c["id"] for c in data["cards"]] == ["golden_revolver", "pocket_pistol"]
    assert data["owned"] == {"golden_revolver": 1, "pocket_pistol": 2}
    revolver = data["cards"][0]
    assert revolver["image"] == "/f/cards/assets/images/weapon.svg"
    assert revolver["kind_name"] == "Weapon"
    assert revolver["weapon"]["damage"] > 0
    assert revolver["weapon"]["weapon_type"]
    assert revolver["character"] is None


async def test_missing_cards_tell_only_their_kind_and_rarity(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "gunslinger", "longbow", "longbow")
    response = await client.get("/api/player")
    missing = response.json()["missing"]
    assert all(set(m) == {"kind", "kind_name", "rarity", "count"} for m in missing)
    assert sum(m["count"] for m in missing) == len(settings.cards) - 3  # one is unobtainable
    order = list(settings.rarities)
    ranks = [order.index(m["rarity"]) for m in missing]
    assert ranks == sorted(ranks, reverse=True), "rarest first"
    for card in settings.cards:
        if card.id not in ("gunslinger", "longbow"):
            assert card.id not in response.text
            assert card.name not in response.text


async def test_choosing_a_character_needs_its_card(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    response = await client.put("/api/character", json={"character": "sharpshooter"})
    assert response.status_code == 422
    assert response.json()["detail"] == ["You don't own Sharpshooter."]
    slots: dict[str, dict[str, list[str]]] = {"slots": {"weapons": []}}
    assert (await client.put("/api/loadout/sharpshooter", json=slots)).status_code == 422

    await give(storage, settings, "sharpshooter")
    response = await client.put("/api/character", json={"character": "sharpshooter"})
    assert response.json()["active_character"] == "sharpshooter"
    data = (await client.get("/api/player")).json()
    assert data["active_character"] == "sharpshooter"
    assert [c["id"] for c in data["characters"]] == ["gunslinger", "sharpshooter"]
    [card] = data["cards"]
    assert card["kind"] == "character"
    assert card["equipable"] is False
    assert card["size"] is None
    assert card["image"] == "/f/cards/assets/images/character.svg"
    sharpshooter = settings.character_by_id["sharpshooter"]
    assert card["character"]["stats"] == sharpshooter.stats.model_dump()
    assert [s["name"] for s in card["character"]["slots"]] == [g.name for g in sharpshooter.slots]
    assert card["weapon"] is None

    response = await client.put("/api/character", json={"character": "nobody"})
    assert response.status_code == 422


async def test_cards_show_their_passive(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "heirloom_rifle", "duelist", "pocket_pistol")
    data = (await client.get("/api/player")).json()
    passives = {card["id"]: card["passive"] for card in data["cards"]}
    assert passives["heirloom_rifle"]["name"] == "Zeroed In"
    assert passives["duelist"]["name"] == "Adrenaline Rush"
    assert passives["pocket_pistol"] is None
    choices = {c["id"]: c["passive"] for c in data["characters"]}
    assert choices["duelist"]["name"] == "Adrenaline Rush"
    assert choices["gunslinger"] is None


async def test_losing_the_character_card_falls_back_to_the_default(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "sharpshooter")
    await client.put("/api/character", json={"character": "sharpshooter"})
    await storage.run(lambda db: store.set_card_count(db, ALICE.id, "sharpshooter", 0))

    data = (await client.get("/api/player")).json()
    assert data["active_character"] == settings.default_character
    assert await storage.run(lambda db: store.active_character_id(db, ALICE.id)) == "sharpshooter"


async def test_pulled_characters_are_not_auto_equipped(
    storage: FeatureStorage, settings: CardsGame
):
    added = await storage.run(
        lambda db: store.receive_cards(
            db, settings, ALICE, [settings.card_by_id["sharpshooter"]], equip=True
        )
    )
    assert added == []


async def test_saving_a_loadout(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "pocket_pistol", "longbow", "fanning")
    slots = {"weapons": ["longbow", "pocket_pistol"], "passives": ["fanning"]}
    response = await client.put("/api/loadout/gunslinger", json={"slots": slots})

    assert response.status_code == 200
    saved = response.json()["loadouts"]["gunslinger"]
    assert saved["weapons"] == ["longbow", "pocket_pistol"]
    assert saved["passives"] == ["fanning"]
    loadout = await storage.run(lambda db: store.loadout_of(db, ALICE.id, "gunslinger"))
    assert loadout == {"weapons": ["longbow", "pocket_pistol"], "passives": ["fanning"]}


async def test_a_loadout_breaking_the_rules_is_refused_with_reasons(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    await give(storage, settings, "pocket_pistol", "fanning")
    slots = {"weapons": ["pocket_pistol", "pocket_pistol", "fanning"]}
    response = await client.put("/api/loadout/gunslinger", json={"slots": slots})

    assert response.status_code == 422
    assert response.json()["detail"] == [
        "Fanning can't go into Weapons.",
        "Pocket Pistol: 2 equipped, but you own 1.",
    ]
    loadout = await storage.run(lambda db: store.loadout_of(db, ALICE.id, "gunslinger"))
    assert loadout == {}, "nothing is saved"


async def test_unknown_character_loadout_is_404(client: httpx2.AsyncClient):
    response = await client.put("/api/loadout/nobody", json={"slots": {}})
    assert response.status_code == 404


async def test_player_data_has_duel_stats_and_latest_duels(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
):
    assert (await client.get("/api/player")).json()["duels"] == {
        "stats": {"wins": 0, "losses": 0, "draws": 0},
        "history": [],
    }
    bob = Viewer(id="2", login="bob", display_name="Bob")
    await storage.run(lambda db: store.upsert_player(db, bob))
    for day, winner in [(1, ALICE.id), (2, None), (3, bob.id)]:
        record = store.DuelRecord(
            fought_at=f"2026-12-0{day}T10:00:00+00:00",
            seed=1,
            player_a=bob.id,
            player_b=ALICE.id,
            character_a="sharpshooter",
            character_b="gunslinger",
            winner=winner,
            duration=20.0,
        )
        await storage.run(lambda db, r=record: store.record_duel(db, r))

    duels = (await client.get("/api/player")).json()["duels"]
    assert duels["stats"] == {"wins": 1, "losses": 1, "draws": 1}
    assert [d["result"] for d in duels["history"]] == ["loss", "draw", "win"]
    latest = duels["history"][0]
    assert (latest["opponent"], latest["character"]) == ("Bob", "Gunslinger")
    assert len(duels["history"]) <= settings.duels.page_history


async def test_a_card_restricted_later_is_kept_but_not_used(
    storage: FeatureStorage, settings: CardsGame, restrict: Restrict
):
    await give(storage, settings, "longbow", "sharpshooter")
    await storage.run(
        lambda db: (
            store.replace_loadout(db, ALICE.id, "gunslinger", {"weapons": ["longbow"]}),
            store.set_active_character(db, ALICE.id, "sharpshooter"),
        )
    )
    changed = restrict(settings, {"longbow": "trophy", "sharpshooter": "unobtainable"})
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.viewer = ALICE
        return await call_next(request)

    app.include_router(player_router(changed, storage), prefix="/api")
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        data = (await client.get("/api/player")).json()
        shown = {c["id"]: (c["restriction"], c["equipable"]) for c in data["cards"]}
        assert shown == {"longbow": ("Trophy", False), "sharpshooter": ("Unobtainable", False)}
        assert data["active_character"] == "gunslinger"
        assert "longbow" not in str(data["loadouts"])

        slots = {"slots": {"weapons": ["longbow"]}}
        refused = await client.put("/api/loadout/gunslinger", json=slots)
        assert refused.status_code == 422
        assert refused.json()["detail"] == ["Longbow can't be equipped by players."]
        refused = await client.put("/api/character", json={"character": "sharpshooter"})
        assert refused.json()["detail"] == ["Sharpshooter can't be played."]
        boss = await client.put("/api/character", json={"character": "bandit_king"})
        assert boss.status_code == 422
