"""The admin API, behind a stand-in for the web server that logs in an admin."""

import random
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI, Request, Response

from tg_contracts import Viewer
from tg_feature_cards import CardsSettings, feature, store
from tg_feature_cards.admin_api import admin_router
from tg_runtime import ConfigStore, FeatureStorage

ADMIN = Viewer(id="9", login="boss", display_name="Boss")
ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob_99", display_name="Bobby")
URL = f"/admin/players/{ALICE.id}"


@pytest.fixture
def settings(tmp_path: Path) -> CardsSettings:
    return feature.load(ConfigStore(tmp_path, environ={})).settings


@pytest.fixture
async def storage(tmp_path: Path) -> AsyncGenerator[FeatureStorage]:
    storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
    await storage.run(lambda db: [store.upsert_player(db, v) for v in (ALICE, BOB)])
    yield storage
    await storage.close()


@pytest.fixture
async def client(
    settings: CardsSettings, storage: FeatureStorage
) -> AsyncGenerator[httpx2.AsyncClient]:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        # What the game host's server does for admins (it also refuses everyone else).
        request.state.viewer = ADMIN
        request.state.admin = True
        return await call_next(request)

    app.include_router(admin_router(settings, storage, random.Random(1)), prefix="/admin")
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def give(storage: FeatureStorage, settings: CardsSettings, *card_ids: str) -> None:
    cards = [settings.card_by_id[card_id] for card_id in card_ids]
    await storage.run(lambda db: store.receive_cards(db, settings, ALICE, cards, equip=True))


async def test_finding_players_by_login_or_name(storage: FeatureStorage):
    async def find(query: str) -> list[str]:
        found = await storage.run(lambda db: store.find_players(db, query, 10))
        return [v.id for v in found]

    assert await find("") == [ALICE.id, BOB.id]
    assert await find("BOB") == [BOB.id]  # by display name, any case
    assert await find("_99") == [BOB.id]
    assert await find("%") == [], "LIKE wildcards are taken literally"


async def test_unknown_players_are_404(client: httpx2.AsyncClient):
    assert (await client.get("/admin/players/nobody")).status_code == 404


async def test_player_data_lists_the_whole_catalog(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsSettings
):
    await give(storage, settings, "pocket_pistol", "pocket_pistol")
    data = (await client.get(URL)).json()
    assert data["player"] == ALICE.model_dump()
    assert len(data["cards"]) == len(settings.cards)
    assert data["cards"][0]["id"] == settings.by_rarity(settings.cards)[0].id
    owned = {c["id"]: c["owned"] for c in data["cards"] if c["owned"]}
    assert owned == {"pocket_pistol": 2}
    assert [p["id"] for p in data["packs"]] == ["starter", "armory", "tricks"]
    assert data["stats"] == {"wins": 0, "losses": 0, "draws": 0}


async def test_setting_a_count_unequips_copies_no_longer_owned(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsSettings
):
    await give(storage, settings, "pocket_pistol")
    data = (await client.get(URL)).json()
    gunslinger = next(c for c in data["characters"] if c["id"] == "gunslinger")
    assert "pocket_pistol" in gunslinger["loadout"]["weapons"]

    data = (await client.put(f"{URL}/cards/longbow", json={"count": 3})).json()
    assert next(c["owned"] for c in data["cards"] if c["id"] == "longbow") == 3
    data = (await client.put(f"{URL}/cards/pocket_pistol", json={"count": 0})).json()
    gunslinger = next(c for c in data["characters"] if c["id"] == "gunslinger")
    assert "pocket_pistol" not in gunslinger["loadout"].get("weapons", [])
    owned = await storage.run(lambda db: store.inventory_of(db, ALICE.id))
    assert owned == {"longbow": 3}

    assert (await client.put(f"{URL}/cards/nope", json={"count": 1})).status_code == 404
    assert (await client.put(f"{URL}/cards/longbow", json={"count": -1})).status_code == 422


async def test_cards_no_longer_in_the_catalog_can_be_removed(
    client: httpx2.AsyncClient, storage: FeatureStorage
):
    await storage.run(lambda db: store.add_cards(db, ALICE.id, ["retired_card"]))
    data = (await client.get(URL)).json()
    assert data["cards"][-1] == {
        "id": "retired_card",
        "name": "retired_card",
        "kind_name": "?",
        "rarity": "?",
        "color": "#888",
        "owned": 1,
        "known": False,
    }
    response = await client.put(f"{URL}/cards/retired_card", json={"count": 0})
    assert response.status_code == 200
    assert await storage.run(lambda db: store.inventory_of(db, ALICE.id)) == {}


async def test_opening_a_pack_for_a_player(client: httpx2.AsyncClient, storage: FeatureStorage):
    response = await client.post(f"{URL}/packs/starter")
    assert response.status_code == 200
    pulled = response.json()["cards"]
    assert pulled
    owned = await storage.run(lambda db: store.inventory_of(db, ALICE.id))
    assert sum(owned.values()) == len(pulled)
    assert (await client.post(f"{URL}/packs/nope")).status_code == 404


async def test_character_and_loadout(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsSettings
):
    response = await client.put(f"{URL}/character", json={"character": "sharpshooter"})
    assert response.json()["active_character"] == "sharpshooter"
    assert (await client.put(f"{URL}/character", json={"character": "x"})).status_code == 422

    await give(storage, settings, "longbow")
    response = await client.put(f"{URL}/loadout/gunslinger", json={"slots": {"weapons": []}})
    assert response.status_code == 200
    assert await storage.run(lambda db: store.loadout_of(db, ALICE.id, "gunslinger")) == {}
    too_many = {"weapons": ["longbow", "longbow"]}
    response = await client.put(f"{URL}/loadout/gunslinger", json={"slots": too_many})
    assert response.status_code == 422


async def test_taking_all_cards(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsSettings
):
    await give(storage, settings, "longbow", "fanning")
    await client.put(f"{URL}/character", json={"character": "sharpshooter"})
    data = (await client.delete(f"{URL}/cards")).json()
    assert all(c["owned"] == 0 for c in data["cards"])
    assert data["active_character"] == settings.default_character
    assert all(not any(c["loadout"].values()) for c in data["characters"])


async def duel(storage: FeatureStorage, winner: str | None, at: str) -> None:
    record = store.DuelRecord(
        fought_at=at,
        seed=1,
        player_a=ALICE.id,
        player_b=BOB.id,
        character_a="gunslinger",
        character_b="sharpshooter",
        winner=winner,
        duration=12.5,
    )
    await storage.run(lambda db: store.record_duel(db, record))


async def test_duel_history_and_deleting_duels(client: httpx2.AsyncClient, storage: FeatureStorage):
    await duel(storage, ALICE.id, "2026-12-01T10:00:00+00:00")
    await duel(storage, BOB.id, "2026-12-02T10:00:00+00:00")
    await duel(storage, None, "2026-12-03T10:00:00+00:00")

    data = (await client.get(URL)).json()
    assert data["stats"] == {"wins": 1, "losses": 1, "draws": 1}
    assert [d["result"] for d in data["duels"]] == ["draw", "loss", "win"], "latest first"
    assert data["duels"][0]["opponent"] == "Bobby"
    assert data["duels"][0]["opponent_character"] == "Sharpshooter"

    lost = data["duels"][1]["id"]
    data = (await client.delete(f"{URL}/duels/{lost}")).json()
    assert data["stats"] == {"wins": 1, "losses": 0, "draws": 1}
    assert (await client.delete(f"{URL}/duels/{lost}")).status_code == 404
    bob = await storage.run(lambda db: store.duel_stats(db, BOB.id))
    assert bob is not None
    assert bob.wins == 0, "the opponent's stats change too"

    data = (await client.delete(f"{URL}/duels")).json()
    assert data["duels"] == []
    assert data["stats"] == {"wins": 0, "losses": 0, "draws": 0}
