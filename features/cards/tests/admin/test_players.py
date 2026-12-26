"""The admin API of the tabs on a player."""

import random
from collections.abc import Callable

import httpx2
from fastapi import APIRouter

from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.admin import admin_router
from tg_feature_cards.domain import Availability
from tg_runtime import FeatureStorage

type Restrict = Callable[[CardsGame, dict[str, Availability]], CardsGame]

ALICE = Viewer(id="1", login="alice", display_name="Alice")  # both exist, see conftest.py
BOB = Viewer(id="2", login="bob_99", display_name="Bobby")
URL = f"/admin/players/{ALICE.id}"


async def give(storage: FeatureStorage, settings: CardsGame, *card_ids: str) -> None:
    cards = [settings.card_by_id[card_id] for card_id in card_ids]
    await storage.run(lambda db: store.receive_cards(db, settings, ALICE, cards, equip=True))


async def test_finding_players_by_login_or_name(storage: FeatureStorage):
    async def find(query: str) -> list[str]:
        found = await storage.run(lambda db: store.find_players(db, query))
        return [f.player.id for f in found]

    assert await find("") == [ALICE.id, BOB.id]
    assert await find("BOB") == [BOB.id]  # by display name, any case
    assert await find("_99") == [BOB.id]
    assert await find("%") == [], "LIKE wildcards are taken literally"


async def test_unknown_players_are_404(client: httpx2.AsyncClient):
    assert (await client.get("/admin/players/nobody")).status_code == 404


async def test_player_data_lists_the_whole_catalog(
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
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
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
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
        "kind": None,
        "kind_name": "?",
        "image": None,
        "rarity": "?",
        "color": None,
        "size": None,
        "restriction": None,
        "obtainable": False,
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
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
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
    client: httpx2.AsyncClient, storage: FeatureStorage, settings: CardsGame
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

    await storage.run(lambda db: store.add_cards(db, ALICE.id, ["longbow", "longbow", "fanning"]))
    summaries = await storage.run(lambda db: store.find_players(db, ""))
    assert [(s.owned, s.wins, s.losses) for s in summaries] == [(3, 1, 1), (0, 1, 1)]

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


async def boss_fight(storage: FeatureStorage, day: int, *fighters: Viewer) -> None:
    record = store.BossFightRecord(
        fought_at=f"2026-12-0{day}T10:00:00+00:00",
        seed=1,
        boss="survivor",
        outcome="lost",
        duration=80,
        boss_health=30,
        boss_max_health=120,
        fighters=tuple(
            store.BossFighterRecord(
                player_id=f.id, character="gunslinger", joined_at=5 * i, health=0
            )
            for i, f in enumerate(fighters)
        ),
    )
    await storage.run(lambda db: store.record_boss_fight(db, record))


async def test_boss_fights_are_listed_and_deleted_per_player(
    client: httpx2.AsyncClient, storage: FeatureStorage
):
    await boss_fight(storage, 1, BOB, ALICE)
    await boss_fight(storage, 2, ALICE)
    await boss_fight(storage, 3, BOB)

    data = (await client.get(URL)).json()
    assert data["boss_fights_shown"] == 50
    latest, first = data["boss_fights"]
    assert (latest["fighters"], latest["joined_at"]) == (1, 0)
    assert first == {
        "id": first["id"],
        "fought_at": "2026-12-01T10:00:00+00:00",
        "boss": "Survivor",
        "outcome": "lost",
        "duration": 80,
        "boss_health": 30,
        "boss_max_health": 120,
        "fighters": 2,
        "character": "Gunslinger",
        "joined_at": 5,
        "health": 0,
    }

    data = (await client.delete(f"{URL}/boss_fights/{first['id']}")).json()
    assert [f["id"] for f in data["boss_fights"]] == [latest["id"]]
    assert (await client.delete(f"{URL}/boss_fights/{first['id']}")).status_code == 404
    bobs = (await client.get(f"/admin/players/{BOB.id}")).json()["boss_fights"]
    assert [f["fighters"] for f in bobs] == [1, 1], "the others keep theirs"

    assert (await client.delete(f"{URL}/boss_fights")).json()["boss_fights"] == []
    left = await storage.run(lambda db: db.execute("SELECT COUNT(*) FROM boss_fights").fetchone())
    assert left == (2,), "a fight without fighters is gone"


async def test_restricted_cards(
    storage: FeatureStorage,
    settings: CardsGame,
    restrict: Restrict,
    serve: Callable[[APIRouter], httpx2.AsyncClient],
):
    await give(storage, settings, "longbow", "longbow", "sharpshooter")
    changed = restrict(settings, {"longbow": "unobtainable", "sharpshooter": "trophy"})
    client = serve(admin_router(changed, storage, random.Random(1)))
    cards = {c["id"]: c for c in (await client.get(URL)).json()["cards"]}
    assert (cards["longbow"]["restriction"], cards["longbow"]["obtainable"]) == (
        "Unobtainable",
        False,
    )
    assert (cards["sharpshooter"]["restriction"], cards["sharpshooter"]["obtainable"]) == (
        "Trophy",
        True,
    )

    more = await client.put(f"{URL}/cards/longbow", json={"count": 3})
    assert more.status_code == 422
    assert more.json()["detail"] == ["Longbow is unobtainable: players can't get it."]
    assert (await client.put(f"{URL}/cards/longbow", json={"count": 1})).status_code == 200
    assert (await client.put(f"{URL}/cards/bandit_king", json={"count": 1})).status_code == 422
    assert (await client.put(f"{URL}/cards/sharpshooter", json={"count": 2})).status_code == 200

    refused = await client.put(f"{URL}/character", json={"character": "sharpshooter"})
    assert refused.json()["detail"] == ["Sharpshooter can't be played."]
    refused = await client.put(
        f"{URL}/loadout/gunslinger", json={"slots": {"weapons": ["longbow"]}}
    )
    assert refused.status_code == 422
