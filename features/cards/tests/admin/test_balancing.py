"""The Balancing page's API."""

import httpx2
from pydantic import JsonValue

from tg_feature_cards import CardsGame
from tg_feature_cards.domain import is_equipable


async def test_catalog_summary_for_the_balancing_page(
    client: httpx2.AsyncClient, settings: CardsGame
):
    data = (await client.get("/admin/catalog")).json()
    assert [c["id"] for c in data["characters"]] == [c.id for c in settings.fighters]
    assert [c["id"] for c in data["characters"] if c["kind"] == "boss"] == ["bandit_king"]
    assert (
        data["cards"][0]["id"]
        == settings.by_rarity(c for c in settings.cards if is_equipable(c))[0].id
    )
    assert data["cards"][0]["image"]
    assert data["cards"][0]["rarity"] in {rarity["key"] for rarity in data["rarities"]}
    slots = data["characters"][0]["slots"]
    assert [slot["kinds"] for slot in slots] == [
        ["weapon", "action"],
        ["passive"],
        ["consumable"],
        [],
    ]
    assert data["default_runs"] == settings.balancing.default_runs


async def test_balancing_simulates_every_pair(client: httpx2.AsyncClient):
    body = {
        "contenders": [
            {
                "name": "Gold",
                "character": "gunslinger",
                "loadout": {"weapons": ["golden_revolver"]},
            },
            {
                "name": "Pistol",
                "character": "gunslinger",
                "loadout": {"weapons": ["pocket_pistol"]},
            },
            {
                "name": "Rifle",
                "character": "sharpshooter",
                "loadout": {"weapons": ["hunting_rifle"]},
            },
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
    client: httpx2.AsyncClient, settings: CardsGame
):
    bad: dict[str, JsonValue] = {
        "contenders": [
            {"name": "A", "character": "gunslinger", "loadout": {"weapons": ["nope"]}},
            {"name": "B", "character": "gunslinger", "loadout": {}},
        ],
        "runs": 1,
    }
    response = await client.post("/admin/balance", json=bad)
    assert response.status_code == 422
    assert response.json()["detail"] == ["A: There is no card 'nope'."]

    many: dict[str, JsonValue] = {**bad, "runs": settings.balancing.max_duels + 1}
    response = await client.post("/admin/balance", json=many)
    assert response.status_code == 422
    assert "balancing.max_duels" in response.json()["detail"][0]
