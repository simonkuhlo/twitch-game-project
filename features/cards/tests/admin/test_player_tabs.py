"""The tabs of a player in the admin area, in a real browser."""

import pytest
from playwright.sync_api import Page, Route, expect

from tg_feature_cards import CardsGame

pytestmark = pytest.mark.browser


def test_overview_sums_up(url: str, page: Page, demo_game: CardsGame):
    page.goto(f"{url}/overview")
    facts = page.locator(".fact")
    expect(facts.first).to_contain_text("Gunslinger")
    expect(facts.nth(1)).to_contain_text(f"4 3 of {len(demo_game.cards)} different ones")
    expect(facts.nth(2)).to_contain_text("1")


def test_inventory_is_filtered_and_changed(url: str, page: Page, demo_game: CardsGame):
    page.goto(f"{url}/inventory")
    cards = page.locator(".owned-card")
    expect(cards).to_have_count(3)
    longbow = page.get_by_role("group", name="Longbow")
    copies = longbow.get_by_role("textbox")
    expect(copies).to_have_value("2")
    longbow.get_by_title("One more").click()
    expect(copies).to_have_value("3")
    copies.fill("x")
    copies.press("Enter")
    expect(copies).to_have_value("3")
    copies.fill("7")
    copies.press("Enter")
    expect(page.get_by_text("9 owned")).to_be_visible()

    page.get_by_label("Kind").select_option("Character")
    expect(cards).to_have_count(1)
    page.reload()
    expect(cards).to_have_count(1)  # the address keeps the filter
    page.get_by_label("Kind").select_option("")
    page.get_by_label("Show").select_option("all")
    expect(cards).to_have_count(len(demo_game.cards))
    page.get_by_placeholder("Search cards").fill("longb")
    expect(cards).to_have_count(1)
    longbow.get_by_role("textbox").fill("0")
    longbow.get_by_role("textbox").press("Enter")
    expect(page.get_by_text("2 owned")).to_be_visible()


def test_giving_a_card_and_a_pack_and_taking_all(url: str, page: Page):
    page.goto(f"{url}/inventory")
    page.get_by_label("Card to give").select_option("pocket_pistol")
    page.get_by_role("button", name="Give card").click()
    expect(page.get_by_role("status")).to_have_text("Gave Pocket Pistol.")
    expect(page.get_by_text("5 owned")).to_be_visible()
    page.get_by_role("button", name="Open pack for them").click()
    expect(page.get_by_role("status")).to_contain_text("Pulled: ")
    page.get_by_role("button", name="Take all cards").click()
    expect(page.get_by_text("They own no cards.")).to_be_visible()


def test_characters_are_switched_and_unequipped(url: str, page: Page):
    page.goto(f"{url}/characters")
    first = page.locator(".admin-character").first
    expect(first).to_contain_text("Gunslinger")
    weapons = first.get_by_role("group", name="Weapons")
    expect(weapons).to_contain_text("2 / 3")
    expect(weapons.locator(".empty-slot")).to_have_count(1)
    longbows = weapons.get_by_title("Unequip Longbow")
    longbows.first.click()
    expect(longbows).to_have_count(1)
    expect(weapons).to_contain_text("1 / 3")
    expect(weapons.locator(".empty-slot")).to_have_count(2)
    expect(page.locator(".admin-character").nth(1)).to_contain_text("Nothing equipped. Slots: ")
    page.get_by_role("button", name="Make active").click()
    expect(first).to_contain_text("Sharpshooter")
    expect(first).to_contain_text("Active")


def test_duels_are_listed_and_deleted(url: str, page: Page):
    page.goto(f"{url}/duels")
    expect(page.locator(".data-table tbody tr")).to_have_count(1)
    expect(page.locator(".data-table tbody tr")).to_contain_text("Won")
    page.get_by_role("button", name="Delete", exact=True).click()
    expect(page.get_by_text("No duels.")).to_be_visible()


def test_boss_fights_are_listed_and_deleted(url: str, page: Page):
    page.goto(f"{url}/boss_fights")
    row = page.locator(".data-table tbody tr")
    expect(row).to_have_count(1)
    for text in ("Time was up", "Survivor", "25% health left", "300s", "after 12s", "died"):
        expect(row).to_contain_text(text)
    page.get_by_role("button", name="Delete", exact=True).click()
    expect(page.get_by_text("No boss fights.")).to_be_visible()


def test_a_large_card_covers_all_the_slots_it_takes(url: str, page: Page):
    def enlarge(route: Route) -> None:
        """The demo collection has no card that takes two slots."""
        response = route.fetch()
        data = response.json()
        next(c for c in data["cards"] if c["id"] == "longbow")["size"] = 2
        next(c for c in data["characters"] if c["id"] == "gunslinger")["loadout"] = {
            "weapons": ["longbow"]
        }
        route.fulfill(response=response, json=data)

    page.route("**/api/admin/players/1", enlarge)
    page.goto(f"{url}/characters")
    weapons = page.get_by_role("group", name="Weapons")
    expect(weapons).to_contain_text("2 / 3")
    expect(weapons.locator(".cell")).to_have_count(2)
    card = weapons.locator(".cell").first.bounding_box()
    free = weapons.locator(".empty-slot").bounding_box()
    assert card is not None
    assert free is not None
    assert card["width"] > 2 * free["width"], "two slots and the gap between them"
    assert card["y"] == free["y"], "side by side"
