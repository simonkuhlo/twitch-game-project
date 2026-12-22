"""The admin API, behind a stand-in for the web server that logs in an admin."""

import random
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI, Request, Response
from pydantic import JsonValue, ValidationError

from tg_contracts import (
    FeatureSettingsReported,
    FeatureSettingsSaved,
    SettingsProblem,
    Viewer,
)
from tg_feature_cards import CardsSettings, feature, store
from tg_feature_cards.admin_api import admin_router
from tg_feature_cards.domain import Card, Pack
from tg_feature_cards.domain.combat import Combatant, CombatResult
from tg_feature_cards.duels import ArenaFull
from tg_runtime import ConfigStore, FeatureStorage, NoReplyError

ADMIN = Viewer(id="9", login="boss", display_name="Boss")
ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob_99", display_name="Bobby")
URL = f"/admin/players/{ALICE.id}"


class FakeManager:
    """Stands in for the manager answering ``ctx.read_settings`` / ``ctx.save_settings``."""

    def __init__(self, settings: CardsSettings) -> None:
        self.saved: dict[str, JsonValue] = settings.model_dump(mode="json")
        self.version = "v1"
        self.present = True

    async def read_settings(self) -> FeatureSettingsReported:
        if not self.present:
            raise NoReplyError("nobody")
        return FeatureSettingsReported.model_validate(
            {
                "request_id": UUID_ZERO,
                "feature": "cards",
                "settings": self.saved,
                "version": self.version,
            }
        )

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved:
        def answer(outcome: str, **more: object) -> FeatureSettingsSaved:
            data = {"request_id": UUID_ZERO, "feature": "cards", "outcome": outcome, **more}
            return FeatureSettingsSaved.model_validate(data)

        if version != self.version:
            return answer("stale")
        try:
            CardsSettings.model_validate(settings)
        except ValidationError as error:
            problems = [
                SettingsProblem(path=tuple(e["loc"]), message=e["msg"]) for e in error.errors()
            ]
            return answer("invalid", message="invalid", problems=problems)
        if dict(settings) == self.saved:
            return answer("unchanged", version=self.version)
        self.saved = dict(settings)
        self.version = "v2"
        return answer("saved", version=self.version)


UUID_ZERO = "00000000-0000-0000-0000-000000000000"


@pytest.fixture
def manager(settings: CardsSettings) -> FakeManager:
    return FakeManager(settings)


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
    settings: CardsSettings, storage: FeatureStorage, manager: FakeManager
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

    app.include_router(admin_router(settings, storage, random.Random(1), manager), prefix="/admin")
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
    assert response.status_code == 422  # not owned
    assert response.json()["detail"] == ["Alice doesn't own Sharpshooter. Give the card first."]
    await give(storage, settings, "sharpshooter")
    response = await client.put(f"{URL}/character", json={"character": "sharpshooter"})
    data = response.json()
    assert data["active_character"] == data["chosen_character"] == "sharpshooter"
    assert (await client.put(f"{URL}/character", json={"character": "x"})).status_code == 422

    # Taking the card away keeps the choice, but they play the default again.
    data = (await client.put(f"{URL}/cards/sharpshooter", json={"count": 0})).json()
    assert data["active_character"] == settings.default_character
    assert data["chosen_character"] == "sharpshooter"
    playable = {c["id"]: c["playable"] for c in data["characters"]}
    assert {id for id, can in playable.items() if can} == {"gunslinger"}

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
    await give(storage, settings, "longbow", "fanning", "sharpshooter")
    await client.put(f"{URL}/character", json={"character": "sharpshooter"})
    data = (await client.delete(f"{URL}/cards")).json()
    assert data["chosen_character"] is None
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


async def test_catalog_summary_for_the_balancing_page(
    client: httpx2.AsyncClient, settings: CardsSettings
):
    data = (await client.get("/admin/catalog")).json()
    assert [c["id"] for c in data["characters"]] == [c.id for c in settings.characters]
    assert data["cards"][0]["id"] == settings.by_rarity(settings.cards)[0].id
    assert data["default_runs"] == settings.balancing.default_runs


async def test_balancing_simulates_every_pair(client: httpx2.AsyncClient):
    body = {
        "contenders": [
            {"name": "Gold", "character": "gunslinger", "cards": ["golden_revolver"]},
            {"name": "Pistol", "character": "gunslinger", "cards": ["pocket_pistol"]},
            {"name": "Rifle", "character": "sharpshooter", "cards": ["hunting_rifle"]},
        ],
        "runs": 10,
        "seed": 5,
    }
    result = (await client.post("/admin/balance", json=body)).json()
    assert result["names"] == ["Gold", "Pistol", "Rifle"]
    assert (result["runs"], result["seed"]) == (10, 5)
    assert result["matchups"][0][0] is None
    cell = result["matchups"][0][1]
    assert cell["wins"] + cell["losses"] + cell["draws"] == 10
    assert cell["win_rate"] == cell["wins"] / 10
    assert len(result["overall"]) == 3
    assert (await client.post("/admin/balance", json=body)).json() == result, "same seed"


async def test_balancing_refuses_bad_loadouts_and_too_many_duels(
    client: httpx2.AsyncClient, settings: CardsSettings
):
    bad: dict[str, JsonValue] = {
        "contenders": [
            {"name": "A", "character": "gunslinger", "cards": ["nope"]},
            {"name": "B", "character": "gunslinger", "cards": []},
        ],
        "runs": 1,
    }
    response = await client.post("/admin/balance", json=bad)
    assert response.status_code == 422
    assert response.json()["detail"] == ["A: unknown cards: nope"]

    many: dict[str, JsonValue] = {**bad, "runs": settings.balancing.max_duels + 1}
    response = await client.post("/admin/balance", json=many)
    assert response.status_code == 422
    assert "balancing.max_duels" in response.json()["detail"][0]


async def test_catalog_editor_loads_and_saves_through_the_manager(
    client: httpx2.AsyncClient,
    manager: FakeManager,
    storage: FeatureStorage,
    settings: CardsSettings,
):
    await give(storage, settings, "pocket_pistol", "pocket_pistol")
    data = (await client.get("/admin/catalog/edit")).json()
    assert data["version"] == "v1"
    assert data["owned"] == {"pocket_pistol": 2}
    assert data["restart_needed"] is False
    assert data["kind_names"]["weapon"] == "Weapon"
    assert data["kind_names"]["character"] == "Character"
    cards = data["cards"]
    first_weapon = next(i for i, card in enumerate(cards) if card["kind"] == "weapon")
    cards[first_weapon]["damage"] = 99
    cards[first_weapon]["passive"] = {
        "name": "Lucky",
        "description": "",
        "rules": [{"on": "hit", "effects": [{"type": "modify", "stat": "damage", "add": 1}]}],
    }

    saved = (await client.put("/admin/catalog/edit", json={"cards": cards, "version": "v1"})).json()
    assert saved["outcome"] == "saved"
    assert saved["version"] == "v2"
    saved_cards = manager.saved["cards"]
    assert isinstance(saved_cards, list)
    assert saved_cards[first_weapon] == cards[first_weapon]
    assert (await client.get("/admin/catalog/edit")).json()["restart_needed"] is True

    stale = await client.put("/admin/catalog/edit", json={"cards": cards, "version": "v1"})
    assert stale.json()["outcome"] == "stale"


async def test_catalog_editor_reports_problems_and_needs_the_manager(
    client: httpx2.AsyncClient, manager: FakeManager
):
    data = (await client.get("/admin/catalog/edit")).json()
    cards = data["cards"]
    cards[1]["rarity"] = "mythic"
    saved = (await client.put("/admin/catalog/edit", json={"cards": cards, "version": "v1"})).json()
    assert saved["outcome"] == "invalid"
    assert saved["problems"]

    manager.present = False
    assert (await client.get("/admin/catalog/edit")).status_code == 503


class Previews:
    def __init__(self) -> None:
        self.packs: list[tuple[str, Pack, list[Card]]] = []
        self.duels: list[tuple[CombatResult, list[Combatant]]] = []
        self.full = False

    async def preview_pack(self, *, viewer: str, pack: Pack, cards: Sequence[Card]) -> None:
        self.packs.append((viewer, pack, list(cards)))

    async def preview_duel(self, *, result: CombatResult, fighters: Sequence[Combatant]) -> None:
        if self.full:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        self.duels.append((result, list(fighters)))


@pytest.fixture
def previews() -> Previews:
    return Previews()


@pytest.fixture
async def sim_client(
    settings: CardsSettings,
    storage: FeatureStorage,
    manager: FakeManager,
    previews: Previews,
) -> AsyncGenerator[httpx2.AsyncClient]:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.viewer = ADMIN
        request.state.admin = True
        return await call_next(request)

    app.include_router(
        admin_router(
            settings,
            storage,
            random.Random(1),
            manager,
            preview_pack=previews.preview_pack,
            preview_duel=previews.preview_duel,
        ),
        prefix="/admin",
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_pack_preview_rolls_and_plays_without_touching_inventory(
    sim_client: httpx2.AsyncClient,
    storage: FeatureStorage,
    previews: Previews,
):
    response = await sim_client.post(
        "/admin/simulate/pack", json={"pack": "starter", "viewer": "Zoe"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["pack"] == "Starter Pack"
    assert body["viewer"] == "Zoe"
    assert body["cards"]
    assert len(previews.packs) == 1
    viewer, pack, cards = previews.packs[0]
    assert (viewer, pack.id) == ("Zoe", "starter")
    assert [c.name for c in cards] == body["cards"]
    assert await storage.run(lambda db: store.inventory_of(db, ALICE.id)) == {}


async def test_pack_preview_shows_exact_cards(sim_client: httpx2.AsyncClient, previews: Previews):
    body = {"pack": "starter", "viewer": "Preview", "cards": ["rusty_revolver", "quick_hand"]}
    response = await sim_client.post("/admin/simulate/pack", json=body)
    assert response.status_code == 200
    assert response.json()["cards"] == ["Rusty Revolver", "Quick Hand"]
    _, _, cards = previews.packs[0]
    assert [c.id for c in cards] == ["rusty_revolver", "quick_hand"]


async def test_pack_preview_rejects_unknown_pack_or_card(sim_client: httpx2.AsyncClient):
    assert (await sim_client.post("/admin/simulate/pack", json={"pack": "nope"})).status_code == 404
    bad = {"pack": "starter", "cards": ["nope"]}
    response = await sim_client.post("/admin/simulate/pack", json=bad)
    assert response.status_code == 422
    assert "nope" in response.json()["detail"][0]


async def test_duel_preview_simulates_and_enqueues_without_side_effects(
    sim_client: httpx2.AsyncClient,
    storage: FeatureStorage,
    previews: Previews,
):
    body = {
        "contenders": [
            {"name": "Alice", "character": "gunslinger", "cards": ["golden_revolver"]},
            {"name": "Bob", "character": "sharpshooter", "cards": ["hunting_rifle"]},
        ],
        "seed": 7,
    }
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert response.status_code == 200
    result = response.json()
    assert result["seed"] == 7
    assert result["winner"] in {"Alice", "Bob", None}
    assert result["duration"] > 0
    assert len(previews.duels) == 1
    combat_result, fighters = previews.duels[0]
    assert [f.name for f in fighters] == ["Alice", "Bob"]
    assert combat_result.duration == result["duration"]
    # No duel recorded, no cards burned/changed.
    alice = await storage.run(lambda db: store.duel_stats(db, ALICE.id))
    assert alice is None or (alice.wins, alice.losses, alice.draws) == (0, 0, 0)
    assert await storage.run(lambda db: store.inventory_of(db, ALICE.id)) == {}


async def test_duel_preview_rejects_bad_loadout_and_full_arena(
    sim_client: httpx2.AsyncClient, previews: Previews
):
    bad: dict[str, JsonValue] = {
        "contenders": [
            {"name": "A", "character": "gunslinger", "cards": ["nope"]},
            {"name": "B", "character": "gunslinger", "cards": []},
        ],
    }
    response = await sim_client.post("/admin/simulate/duel", json=bad)
    assert response.status_code == 422

    previews.full = True
    body = {
        "contenders": [
            {"name": "A", "character": "gunslinger", "cards": ["golden_revolver"]},
            {"name": "B", "character": "sharpshooter", "cards": ["hunting_rifle"]},
        ],
        "seed": 1,
    }
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert response.status_code == 409


async def test_catalog_summary_includes_packs_for_simulators(client: httpx2.AsyncClient):
    data = (await client.get("/admin/catalog")).json()
    assert [p["id"] for p in data["packs"]] == ["starter", "armory", "tricks"]
    assert any(c["kind_name"] == "Character" for c in data["all_cards"])
