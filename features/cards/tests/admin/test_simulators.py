"""The Simulators page's API."""

import random
from collections.abc import Callable, Mapping, Sequence
from uuid import uuid4

import httpx2
import pytest
from fastapi import APIRouter
from pydantic import JsonValue

from tg_contracts import FeatureSettingsReported, FeatureSettingsSaved, TriggerSpec, Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.admin import admin_router
from tg_feature_cards.domain import Card, Pack
from tg_feature_cards.domain.combat import Combatant, CombatResult
from tg_feature_cards.duels.queue import ArenaFull
from tg_feature_cards.duels.replay import DATA_VERSION, ReplaySettings
from tg_runtime import FeatureStorage, NoReplyError

ALICE = Viewer(id="1", login="alice", display_name="Alice")  # exists, see conftest.py


class Previews:
    def __init__(self) -> None:
        self.packs: list[tuple[str, Pack, list[Card]]] = []
        self.duels: list[tuple[CombatResult, list[Combatant]]] = []
        self.replays: list[ReplaySettings] = []
        self.full = False

    async def preview_pack(self, *, viewer: str, pack: Pack, cards: Sequence[Card]) -> None:
        self.packs.append((viewer, pack, list(cards)))

    async def preview_duel(
        self, *, result: CombatResult, sides: Sequence[Sequence[Combatant]], replay: ReplaySettings
    ) -> None:
        if self.full:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        self.duels.append((result, [fighter for side in sides for fighter in side]))
        self.replays.append(replay)


class FakeManager:
    """Stands in for the manager answering ``ctx.read_settings`` / ``ctx.save_settings``."""

    def __init__(self) -> None:
        self.saved: dict[str, JsonValue] = {"collections": ["demo"], "duels": {"cooldown": 5}}
        self.locked: tuple[tuple[str, ...], ...] = ()
        self.present = True

    async def read_settings(self) -> FeatureSettingsReported:
        if not self.present:
            raise NoReplyError("nobody")
        return FeatureSettingsReported(
            request_id=uuid4(),
            feature="cards",
            settings=self.saved,
            version="v1",
            locked=self.locked,
        )

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved:
        assert version == "v1"
        self.saved = dict(settings)
        return FeatureSettingsSaved(request_id=uuid4(), feature="cards", outcome="saved")

    async def save_triggers(
        self, action: str, triggers: Sequence[TriggerSpec], *, version: str
    ) -> FeatureSettingsSaved:
        raise NotImplementedError  # see test_rewards.py


@pytest.fixture
def previews() -> Previews:
    return Previews()


@pytest.fixture
def manager() -> FakeManager:
    return FakeManager()


@pytest.fixture
def sim_client(
    settings: CardsGame,
    storage: FeatureStorage,
    previews: Previews,
    manager: FakeManager,
    serve: Callable[[APIRouter], httpx2.AsyncClient],
) -> httpx2.AsyncClient:
    return serve(
        admin_router(
            settings,
            storage,
            random.Random(1),
            preview_pack=previews.preview_pack,
            preview_duel=previews.preview_duel,
            access=manager,
        )
    )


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
        "sides": [
            [
                {
                    "name": "Alice",
                    "character": "gunslinger",
                    "loadout": {"weapons": ["golden_revolver"]},
                }
            ],
            [
                {
                    "name": "Bob",
                    "character": "sharpshooter",
                    "loadout": {"weapons": ["hunting_rifle"]},
                }
            ],
        ],
        "seed": 7,
    }
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert response.status_code == 200
    result = response.json()
    assert result["seed"] == 7
    assert result["winners"] in (["Alice"], ["Bob"], [])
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
        "sides": [
            [{"name": "A", "character": "gunslinger", "loadout": {"weapons": ["nope"]}}],
            [{"name": "B", "character": "gunslinger", "loadout": {}}],
        ],
    }
    response = await sim_client.post("/admin/simulate/duel", json=bad)
    assert response.status_code == 422

    previews.full = True
    body = {
        "sides": [
            [{"name": "A", "character": "gunslinger", "loadout": {"weapons": ["golden_revolver"]}}],
            [{"name": "B", "character": "sharpshooter", "loadout": {"weapons": ["hunting_rifle"]}}],
        ],
        "seed": 1,
    }
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert response.status_code == 409


async def test_catalog_summary_includes_packs_for_simulators(client: httpx2.AsyncClient):
    data = (await client.get("/admin/catalog")).json()
    assert [p["id"] for p in data["packs"]] == ["starter", "armory", "tricks"]
    assert any(c["kind_name"] == "Character" for c in data["all_cards"])


DUEL: dict[str, JsonValue] = {
    "sides": [
        [{"name": "A", "character": "gunslinger", "loadout": {"weapons": ["golden_revolver"]}}],
        [{"name": "B", "character": "sharpshooter", "loadout": {"weapons": ["hunting_rifle"]}}],
    ],
}


def armed(*names: str) -> list[JsonValue]:
    return [
        {"name": n, "character": "gunslinger", "loadout": {"weapons": ["golden_revolver"]}}
        for n in names
    ]


async def test_duel_preview_with_several_fighters_per_side(
    sim_client: httpx2.AsyncClient, previews: Previews
):
    unarmed: JsonValue = {"name": "Dummy", "character": "gunslinger", "loadout": {}}
    body: dict[str, JsonValue] = {"sides": [armed("A", "B", "C"), [unarmed]]}
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert response.status_code == 200
    assert response.json()["winners"] == ["A", "B", "C"]
    [(_, fighters)] = previews.duels
    assert [f.name for f in fighters] == ["A", "B", "C", "Dummy"]


@pytest.mark.parametrize(
    ("sides", "problem"),
    [
        ([armed("A"), []], "1 to 5 fighters"),
        ([armed("A"), armed(*"BCDEFG")], "1 to 5 fighters"),
        ([armed("A", "B"), armed("B")], "different name"),
    ],
)
async def test_duel_preview_refuses_wrong_sides(
    sim_client: httpx2.AsyncClient, previews: Previews, sides: JsonValue, problem: str
):
    response = await sim_client.post("/admin/simulate/duel", json={"sides": sides})
    assert response.status_code == 422
    assert problem in response.json()["detail"][0]
    assert previews.duels == []


@pytest.mark.parametrize(
    ("loadout", "problem"),
    [
        ({"passives": ["longbow"]}, "A: Longbow can't go into Passives."),
        ({"weapons": ["longbow"] * 4}, "A: Weapons holds 3, but the cards need 4."),
        ({"pockets": ["longbow"]}, "A: Gunslinger has no slot group 'pockets'."),
    ],
)
async def test_duel_preview_refuses_cards_that_dont_fit_their_slots(
    sim_client: httpx2.AsyncClient, previews: Previews, loadout: JsonValue, problem: str
):
    fighter: JsonValue = {"name": "A", "character": "gunslinger", "loadout": loadout}
    body: dict[str, JsonValue] = {"sides": [[fighter], armed("B")]}
    response = await sim_client.post("/admin/simulate/duel", json=body)
    assert (response.status_code, response.json()["detail"]) == (422, [problem])
    assert previews.duels == []


async def test_fighters_keep_their_slots_and_need_no_copies(
    sim_client: httpx2.AsyncClient, previews: Previews
):
    """The Universal slot comes last, even with free weapon slots; nobody owns two longbows."""
    loadout: JsonValue = {"universal": ["longbow"], "weapons": ["pocket_pistol", "longbow"]}
    fighter: JsonValue = {"name": "A", "character": "gunslinger", "loadout": loadout}
    body: dict[str, JsonValue] = {"sides": [[fighter], armed("B")]}
    assert (await sim_client.post("/admin/simulate/duel", json=body)).status_code == 200
    [(_, fighters)] = previews.duels
    assert [w.id for w in fighters[0].action_cards] == ["pocket_pistol", "longbow", "longbow"]


async def test_random_fighters_can_fight(sim_client: httpx2.AsyncClient):
    fighters = (await sim_client.get("/admin/simulate/fighters?count=4")).json()
    assert len(fighters) == 4
    named: list[JsonValue] = [{"name": str(i), **fighter} for i, fighter in enumerate(fighters)]
    body: dict[str, JsonValue] = {"sides": [named[:2], named[2:]]}
    assert (await sim_client.post("/admin/simulate/duel", json=body)).status_code == 200


async def test_duel_preview_can_try_out_replay_settings(
    sim_client: httpx2.AsyncClient, previews: Previews, settings: CardsGame, manager: FakeManager
):
    before = dict(manager.saved)
    assert (await sim_client.post("/admin/simulate/duel", json=DUEL)).status_code == 200
    tried: dict[str, JsonValue] = {"speed": 0.5, "usual_rate": "lasting"}
    response = await sim_client.post("/admin/simulate/duel", json=DUEL | {"replay": tried})
    assert response.status_code == 200
    assert previews.replays == [
        settings.duels.replay,
        ReplaySettings(speed=0.5, usual_rate="lasting"),
    ]
    assert manager.saved == before, "trying out saves nothing"

    tried["usual_rate"] = "round"
    response = await sim_client.post("/admin/simulate/duel", json=DUEL | {"replay": tried})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "replay", "usual_rate"]


async def test_replay_settings_are_saved_through_the_manager(
    sim_client: httpx2.AsyncClient, manager: FakeManager
):
    options = (await sim_client.get("/admin/simulate/replay")).json()
    assert options["replay"] == ReplaySettings().model_dump(mode="json")
    assert "usual_rate" in options["json_schema"]["properties"]
    assert options["data_version"] == DATA_VERSION

    changed = options["replay"] | {"speed": 0.5}
    assert (await sim_client.put("/admin/simulate/replay", json=changed)).status_code == 200
    assert manager.saved == {
        "collections": ["demo"],
        "duels": {"cooldown": 5, "replay": changed},
    }
    assert (await sim_client.get("/admin/simulate/replay")).json()["replay"] == changed


@pytest.mark.parametrize("locked", [("duels",), ("duels", "replay", "speed")])
async def test_replay_settings_locked_elsewhere_are_not_saved(
    sim_client: httpx2.AsyncClient, manager: FakeManager, locked: tuple[str, ...]
):
    before = manager.saved
    manager.locked = (("collections",), locked)
    response = await sim_client.put("/admin/simulate/replay", json={})
    assert response.status_code == 409
    assert "duels.replay" in response.json()["detail"]
    assert manager.saved == before


async def test_without_a_manager_the_replay_settings_can_only_be_tried(
    sim_client: httpx2.AsyncClient, manager: FakeManager, settings: CardsGame
):
    manager.present = False
    options = (await sim_client.get("/admin/simulate/replay")).json()
    assert options["replay"] == settings.duels.replay.model_dump(mode="json")
    assert (await sim_client.put("/admin/simulate/replay", json={})).status_code == 503
