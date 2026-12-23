"""The Balancing page's API."""

import httpx2
from pydantic import JsonValue

from tg_feature_cards import CardsGame


async def test_catalog_summary_for_the_balancing_page(
    client: httpx2.AsyncClient, settings: CardsGame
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
    client: httpx2.AsyncClient, settings: CardsGame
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
