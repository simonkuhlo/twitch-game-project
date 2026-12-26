"""The fighters of the Simulators and Balancing pages, edited as slots in a real browser."""

import json

import pytest
from playwright.sync_api import Locator, Page, expect

pytestmark = pytest.mark.browser

DUEL = "/tools/simulators/duel"
SIDES = "tgame.cards.simulator.sides"


def remember(page: Page, url: str, key: str, value: object) -> None:
    """What an earlier visit left in the browser."""
    page.goto(f"{url}/f/cards/card.css")
    page.evaluate("([key, value]) => localStorage.setItem(key, value)", [key, json.dumps(value)])


def fighters(
    page: Page, url: str, first: dict[str, object] | None = None
) -> tuple[Locator, Locator]:
    """The duel simulator with two gunslingers, ``first`` with these slots."""
    loadouts: dict[str, dict[str, object]] = {"A": first or {}, "B": {}}
    sides = [
        [{"name": name, "character": "gunslinger", "loadout": loadout}]
        for name, loadout in loadouts.items()
    ]
    remember(page, url, SIDES, sides)
    page.goto(url + DUEL)
    return fighter(page, "A"), fighter(page, "B")


def fighter(page: Page, name: str) -> Locator:
    return page.locator(".contender").and_(page.get_by_role("group", name=name, exact=True))


def slots(fighter: Locator, name: str) -> Locator:
    return fighter.locator(".groups").get_by_role("group", name=name, exact=True)


def tile(fighter: Locator, name: str) -> Locator:
    return fighter.locator(".picker").get_by_role("group", name=name, exact=True)


def drag(page: Page, handle: Locator, target: Locator) -> None:
    handle.hover()
    page.mouse.down()
    target.hover()
    page.mouse.up()


def test_slots_are_filled_reordered_and_emptied(url: str, page: Page):
    a, _ = fighters(page, url)
    weapons = slots(a, "Weapons")
    expect(weapons).to_contain_text("0 / 3")
    expect(weapons.locator(".empty-slot")).to_have_count(3)
    expect(page.locator(".picker")).to_have_count(0)

    weapons.get_by_role("button", name="Weapons").click()
    expect(tile(a, "Quick Hand")).to_have_count(0)  # no weapon
    tile(a, "Longbow").get_by_role("button", name="Equip").click()
    tile(a, "Longbow").get_by_role("button", name="Equip").click()  # nobody has to own two
    tile(a, "Pocket Pistol").get_by_role("button", name="Equip").click()
    names = weapons.locator(".card-name")
    expect(names).to_have_text(["Longbow", "Longbow", "Pocket Pistol"])
    expect(tile(a, "Golden Revolver")).to_contain_text("Needs 1 slot, 0 free")
    expect(tile(a, "Golden Revolver").get_by_role("button", name="Equip")).to_have_count(0)

    weapons.get_by_role("button", name="Move Pocket Pistol forward").click()
    weapons.get_by_role("button", name="Remove Longbow").first.click()
    expect(names).to_have_text(["Pocket Pistol", "Longbow"])
    a.get_by_role("button", name="Done").click()
    expect(page.locator(".picker")).to_have_count(0)

    with page.expect_request("**/simulate/duel") as request:
        page.get_by_role("button", name="Play on overlay").click()
    sent = json.loads(request.value.post_data or "")
    assert sent["sides"][0][0]["loadout"]["weapons"] == ["pocket_pistol", "longbow"]
    expect(page.locator(".notice")).to_contain_text("Played duel")


def test_one_picker_at_a_time_and_cards_stay_with_their_fighter(url: str, page: Page):
    a, b = fighters(page, url, {"weapons": ["longbow"]})
    slots(a, "Weapons").get_by_role("button", name="Weapons").click()
    slots(b, "Passives").get_by_role("button", name="Passives").click()
    expect(page.locator(".picker")).to_have_count(1)
    expect(tile(b, "Quick Hand")).to_be_visible()

    drag(
        page,
        slots(a, "Weapons").locator(".card-face"),
        slots(b, "Weapons").locator(".empty-slot").first,
    )
    expect(slots(b, "Weapons")).to_contain_text("0 / 3")
    expect(slots(a, "Weapons")).to_contain_text("1 / 3")
    drag(
        page,
        slots(a, "Weapons").locator(".card-face"),
        slots(a, "Passives").locator(".empty-slot").first,
    )
    expect(slots(a, "Weapons")).to_contain_text("1 / 3")  # no passive
    drag(
        page,
        slots(a, "Weapons").locator(".card-face"),
        slots(a, "Universal").locator(".empty-slot"),
    )
    expect(slots(a, "Universal")).to_contain_text("Longbow")
    expect(slots(a, "Weapons")).to_contain_text("0 / 3")


def test_another_character_keeps_what_fits(url: str, page: Page):
    a, _ = fighters(
        page,
        url,
        {"weapons": ["longbow", "pocket_pistol", "golden_revolver"], "passives": ["fanning"]},
    )
    a.get_by_label("Character").select_option("Sharpshooter")  # two weapon slots
    expect(slots(a, "Weapons").locator(".card-name")).to_have_text(["Longbow", "Pocket Pistol"])
    expect(slots(a, "Universal").locator(".card-name")).to_have_text(["Golden Revolver"])
    expect(slots(a, "Passives").locator(".card-name")).to_have_text(["Fanning"])


def test_headings_of_small_slot_groups_dont_overlap(url: str, page: Page):
    a, _ = fighters(page, url)
    a.get_by_label("Character").select_option("Duelist")  # one consumable slot
    expect(slots(a, "Consumables")).to_contain_text("0 / 1")
    for head in a.locator(".group-head").all():
        assert head.evaluate("(el) => el.scrollWidth <= el.clientWidth")


def test_a_player_is_added_with_their_slots_and_everyone_randomized(url: str, page: Page):
    fighters(page, url)
    page.get_by_placeholder("Add a player...").first.fill("ali")
    page.get_by_role("button", name="Alice").click()
    alice = fighter(page, "Alice")
    expect(slots(alice, "Weapons").locator(".card-name")).to_have_text(["Longbow", "Longbow"])
    expect(slots(alice, "Passives").locator(".card-name")).to_have_text(["Fanning"])

    page.get_by_role("button", name="Randomize everyone").click()
    for name in ("A", "B", "Alice"):
        expect(fighter(page, name).locator(".groups .card-face").first).to_be_visible()


@pytest.mark.parametrize("tool", ["simulators", "balance"])
def test_fighters_saved_as_a_list_of_cards_are_put_into_slots(url: str, page: Page, tool: str):
    """That is how browsers remembered them before #293; "gone" is no longer in the game."""
    cards = ["longbow", "gone", "fanning"]
    old = [{"name": n, "character": "gunslinger", "cards": cards} for n in ("Old", "Older")]
    if tool == "balance":
        remember(page, url, "tgame.cards.balancing", {"contenders": old, "runs": 7})
        page.goto(f"{url}/tools/balance")
        expect(page.get_by_label("Duels per pair")).to_have_value("7")
    else:
        remember(page, url, SIDES, [old[:1], old[1:]])
        page.goto(url + DUEL)
    for name in ("Old", "Older"):
        expect(slots(fighter(page, name), "Weapons").locator(".card-name")).to_have_text(
            ["Longbow"]
        )
        expect(slots(fighter(page, name), "Passives").locator(".card-name")).to_have_text(
            ["Fanning"]
        )


def test_balancing_simulates_and_copies_loadouts(url: str, page: Page):
    page.goto(f"{url}/tools/balance")
    first = fighter(page, "Loadout 1")
    slots(first, "Universal").locator(".empty-slot").click()
    tile(first, "Longbow").get_by_role("button", name="Equip").click()
    first.get_by_role("button", name="Copy").click()
    expect(page.locator(".contender")).to_have_count(3)
    expect(page.locator(".contender").nth(2)).to_contain_text("Longbow")
    page.get_by_label("Duels per pair").fill("2")
    page.get_by_role("button", name="Simulate").click()
    expect(page.locator("table.matrix")).to_contain_text("Loadout 1")
