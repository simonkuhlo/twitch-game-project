"""The Card catalog pages of a running system: what they write, and what the game makes of it."""

import re
import time
import tomllib
from base64 import b64decode
from typing import Any

import pytest
from playwright.sync_api import Dialog, Page, expect

from tg_runtime.testing import TIMEOUT_S, RunningSystem

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("logged_in")]


def open_catalog(live: RunningSystem, page: Page, path: str = "") -> None:
    page.goto(f"{live.player_url}/admin/f/cards/catalog{path}")


def collection_file(live: RunningSystem, collection: str) -> str:
    folder = live.data / "cards" / "collections" / collection
    return (folder / "collection.toml").read_text(encoding="utf-8")


def saved_card(live: RunningSystem, card_id: str) -> dict[str, Any]:
    cards = tomllib.loads(collection_file(live, "demo"))["cards"]
    return next(card for card in cards if card["id"] == card_id)


def save(page: Page, text: str) -> None:
    page.get_by_role("button", name=re.compile("^(Save|Create)$")).click()
    expect(page.get_by_role("status")).to_have_text(text)


def test_the_card_list_filters_sorts_and_keeps_its_address(live: RunningSystem, page: Page):
    page.goto(f"{live.player_url}/admin")
    page.get_by_role("link", name="Card catalog").click()
    page.get_by_role("link", name="Demo").click()
    page.get_by_label("Kind").select_option("character")
    names = page.locator("tbody a")
    expect(names).to_have_text(["Duelist", "Gunslinger", "Sharpshooter", "Survivor"])
    page.get_by_role("button", name="Name").click()
    expect(names.first).to_have_text("Survivor")
    names.first.click()
    expect(page.get_by_role("heading", name="Survivor")).to_be_visible()
    page.go_back()
    expect(names.first).to_have_text("Survivor")
    page.get_by_label("Search cards").fill("duel")
    expect(names).to_have_text(["Duelist"])


def test_a_card_is_created_duplicated_and_deleted(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/new/weapon")
    page.get_by_label("Name", exact=True).fill("Old Blaster!")
    expect(page.get_by_label("Id", exact=True)).to_have_value("old_blaster")
    page.get_by_label("Damage", exact=True).fill("33")
    preview = page.get_by_label("Preview")
    expect(preview).to_contain_text("Old Blaster!")
    expect(preview).to_contain_text("33")
    save(page, "Old Blaster! was created.")
    expect(page).to_have_url(re.compile("/demo/cards/old_blaster$"))
    assert saved_card(live, "old_blaster")["damage"] == 33

    page.get_by_role("link", name="Duplicate").click()
    expect(page.get_by_label("Id", exact=True)).to_have_value("old_blaster_copy")
    # A copy can be saved as it is; a refusal keeps what was typed.
    page.get_by_label("Accuracy %").fill("300")
    page.get_by_role("button", name="Create").click()
    expect(page.get_by_role("alert")).to_contain_text("accuracy")
    page.get_by_label("Accuracy %").fill("90")
    save(page, "Old Blaster! (copy) was created.")
    assert saved_card(live, "old_blaster_copy")["damage"] == 33

    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Delete").click()
    expect(page.get_by_role("status")).to_have_text("Old Blaster! (copy) was deleted.")
    assert "old_blaster_copy" not in collection_file(live, "demo")


def test_every_card_is_saved_as_it_was(live: RunningSystem, page: Page):
    before = tomllib.loads(collection_file(live, "demo"))
    for card in before["cards"]:
        open_catalog(live, page, f"/demo/cards/{card['id']}")
        expect(page.get_by_role("button", name="Save", exact=True)).to_be_disabled()
        page.get_by_label("Description").fill("New text")
        save(page, f"{card['name']} was saved.")
        assert saved_card(live, card["id"]) == card | {"description": "New text"}


def test_the_rule_builder_writes_every_effect(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/new/passive")
    page.get_by_label("Name", exact=True).fill("Everything")
    page.get_by_role("button", name="Add a rule").click()
    first = page.get_by_role("region", name="Rule 1")
    first.get_by_label("Trigger of rule 1").select_option("damage_taken")
    first.get_by_label("Health of rule 1").fill("40")
    kind = first.get_by_label("Kind of effect 1 of rule 1")
    expect(kind.locator("option[value=block]")).to_have_count(0)
    first.get_by_label("How of effect 1 of rule 1").select_option("both")
    first.get_by_label("Stat of effect 1 of rule 1").select_option("damage")
    first.get_by_label("Add of effect 1 of rule 1").fill("5")
    first.get_by_label("Multiply of effect 1 of rule 1").fill("1.5")
    first.get_by_label("Duration of effect 1 of rule 1").select_option("seconds")
    first.get_by_label("Seconds of effect 1 of rule 1").fill("4")
    first.get_by_label("Target of effect 1 of rule 1").select_option("enemies")
    first.get_by_label("Weapons of effect 1 of rule 1", exact=True).select_option("some")
    first.get_by_label("Weapons of effect 1 of rule 1: pistol").check()
    first.get_by_text("More").first.click()
    first.get_by_label("Stack of effect 1 of rule 1").fill("anger")
    first.get_by_label("Most stacks of effect 1 of rule 1").fill("3")
    first.get_by_role("button", name="Add an effect").click()
    first.get_by_label("Kind of effect 2 of rule 1").select_option("reset")
    expect(first.get_by_label("Stack of effect 2 of rule 1")).to_have_value("anger")
    first.get_by_role("button", name="Add an effect").click()
    first.get_by_label("Kind of effect 3 of rule 1").select_option("set_health")
    first.get_by_label("Health of effect 3 of rule 1").fill("7")
    first.get_by_role("button", name="Add an effect").click()
    first.get_by_label("Kind of effect 4 of rule 1").select_option("set_targeting")
    first.get_by_label("Preference of effect 4 of rule 1").select_option("most_damage")
    first.get_by_label("Strength of effect 4 of rule 1").fill("8")
    first.get_by_label("Duration of effect 4 of rule 1").select_option("seconds")
    first.get_by_label("Seconds of effect 4 of rule 1").fill("6")
    first.get_by_role("button", name="Add an effect").click()
    filtered = first.get_by_label("Weapons of effect 5 of rule 1", exact=True)
    expect(filtered).to_be_visible()
    first.get_by_label("Stat of effect 5 of rule 1").select_option("threat")
    expect(filtered).to_have_count(0)
    first.get_by_label("Target of effect 5 of rule 1").select_option("allies")
    first.get_by_role("button", name="Add an effect").click()
    first.get_by_label("Kind of effect 6 of rule 1").select_option("heal")
    first.get_by_label("Amount of effect 6 of rule 1").fill("15")
    first.get_by_role("button", name="Add an effect").click()
    first.get_by_label("Kind of effect 7 of rule 1").select_option("damage")
    expect(first.get_by_label("Target of effect 7 of rule 1")).to_have_value("enemies")

    page.get_by_role("button", name="Add a rule").click()
    second = page.get_by_role("region", name="Rule 2")
    second.get_by_label("Trigger of rule 2").select_option("incoming_crit")
    second.get_by_label("Kind of effect 1 of rule 2").select_option("block")
    second.get_by_text("More").click()
    second.get_by_label("Limit of rule 2").fill("2")
    save(page, "Everything was created.")
    assert saved_card(live, "everything")["rules"] == [
        {
            "on": "damage_taken",
            "health_below": 40,
            "effects": [
                {
                    "type": "modify",
                    "stat": "damage",
                    "add": 5,
                    "multiply": 1.5,
                    "duration": 4,
                    "target": "enemies",
                    "weapon_types": ["pistol"],
                    "stack": "anger",
                    "max_stacks": 3,
                },
                {"type": "reset", "stack": "anger"},
                {"type": "set_health", "health": 7},
                {
                    "type": "set_targeting",
                    "prefer": "most_damage",
                    "strength": 8,
                    "duration": 6,
                },
                {"type": "modify", "stat": "threat", "add": 1, "target": "allies"},
                {"type": "heal", "amount": 15},
                {"type": "damage", "amount": 10, "target": "enemies"},
            ],
        },
        {"on": "incoming_crit", "max_fires": 2, "effects": [{"type": "block"}]},
    ]

    # What no longer fits another trigger goes away.
    second.get_by_label("Trigger of rule 2").select_option("hit")
    first.get_by_label("Trigger of rule 1").select_option("miss")
    save(page, "Everything was saved.")
    rules = saved_card(live, "everything")["rules"]
    assert "health_below" not in rules[0]
    assert rules[1]["effects"] == [{"type": "modify", "stat": "crit_chance", "add": 1}]
    first.get_by_label("Trigger of rule 1").select_option("combat_start")
    save(page, "Everything was saved.")
    expect(page.get_by_text("Unsaved changes", exact=True)).to_have_count(0)
    left = [e["type"] for e in saved_card(live, "everything")["rules"][0]["effects"]]
    assert left == ["modify", "reset", "set_health", "set_targeting", "modify"]


def test_an_action_card_and_when_it_is_ready(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/new/action")
    page.get_by_label("Name", exact=True).fill("Hot Soup")
    page.get_by_label("Cycle time (s)").fill("6")
    page.get_by_label("Only below % health").fill("50")
    page.get_by_label("Uses per fight").fill("2")
    page.get_by_label("First ready after (s)").fill("3")
    used = page.get_by_role("region", name="When used")
    kind = used.get_by_label("Kind of effect 1")
    expect(kind.locator("option[value=block]")).to_have_count(0)
    used.get_by_label("Amount of effect 1").fill("30")
    used.get_by_role("button", name="Add an effect").click()
    used.get_by_label("Kind of effect 2").select_option("damage")
    # Its passive concerns this card only, and it has no attacks of its own.
    page.get_by_role("button", name="Add a passive").click()
    page.get_by_label("Passive name").fill("Practice")
    save(page, "Hot Soup was created.")
    saved = saved_card(live, "hot_soup")
    assert saved["cycle_time"] == 6
    assert (saved["health_below"], saved["max_uses"], saved["initial_cooldown"]) == (50, 2, 3)
    assert saved["effects"] == [
        {"type": "heal", "amount": 30},
        {"type": "damage", "amount": 10, "target": "enemies"},
    ]
    assert saved["passive"]["name"] == "Practice"
    # An empty field removes the condition.
    page.get_by_label("Uses per fight").fill("")
    save(page, "Hot Soup was saved.")
    assert "max_uses" not in saved_card(live, "hot_soup")


def test_a_weapons_passive_and_a_characters_slots(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/cards/pocket_pistol")
    page.get_by_role("button", name="Add a passive").click()
    page.get_by_label("Passive name").fill("Quick Draw")
    page.get_by_label("Passive text").fill("Hits make it stronger.")
    rule = page.get_by_role("region", name="Rule 1")
    # It concerns this weapon only, until told otherwise.
    stat = rule.get_by_label("Stat of effect 1 of rule 1")
    expect(rule.get_by_label("Target of effect 1 of rule 1")).to_have_count(0)
    expect(stat.locator("option[value=max_health]")).to_have_count(0)
    rule.get_by_text("More").first.click()
    rule.get_by_label("Any weapon of effect 1 of rule 1").check()
    stat.select_option("max_health")
    save(page, "Pocket Pistol was saved.")
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()
    [saved] = saved_card(live, "pocket_pistol")["passive"]["rules"]
    assert saved["effects"] == [
        {"type": "modify", "stat": "max_health", "add": 1, "any_weapon": True}
    ]
    page.get_by_role("button", name="Remove passive").click()
    save(page, "Pocket Pistol was saved.")
    # The same cards as the running ones again.
    expect(page.get_by_text("Saved changes aren't running yet")).to_have_count(0)

    open_catalog(live, page, "/demo/cards/gunslinger")
    page.get_by_role("button", name="Add slots").click()
    page.get_by_label("Name of slot group 5").fill("Side arms")
    page.get_by_label("Side arms accepts Weapon").check()
    page.get_by_label("Slots of Side arms").fill("2")
    page.get_by_label("Name of slot group 1").fill("Guns")
    expect(page.get_by_label("Threat")).to_have_value("1")
    page.get_by_label("Threat").fill("2.5")
    expect(page.get_by_label("Preference strength")).to_have_count(0)
    page.get_by_label("Prefers to attack").select_option("last_target")
    page.get_by_label("Preference strength").fill("8")
    page.get_by_title("Move Side arms up").click()
    save(page, "Gunslinger was saved.")
    gunslinger = saved_card(live, "gunslinger")
    assert gunslinger["stats"]["threat"] == 2.5
    assert gunslinger["targeting"] == {"prefer": "last_target", "strength": 8}
    slots = gunslinger["slots"]
    assert [slot["id"] for slot in slots] == [
        "weapons",
        "passives",
        "consumables",
        "side_arms",
        "universal",
    ]
    assert slots[0]["name"] == "Guns"
    assert slots[3] == {"id": "side_arms", "name": "Side arms", "amount": 2, "kinds": ["weapon"]}
    page.get_by_label("Prefers to attack").select_option("none")
    save(page, "Gunslinger was saved.")
    expect(page.get_by_text("Unsaved changes", exact=True)).to_have_count(0)
    assert "targeting" not in saved_card(live, "gunslinger")


def test_leaving_an_edited_card_asks_first(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/cards/pocket_pistol")
    page.get_by_label("Name", exact=True).fill("Changed")
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.get_by_role("link", name="Packs", exact=True).click()
    expect(page.get_by_label("Name", exact=True)).to_have_value("Changed")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("link", name="Packs", exact=True).click()
    expect(page.get_by_role("link", name="New pack")).to_be_visible()


def test_packs_rarities_and_credits(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/rarities")
    page.get_by_title("Move Uncommon up").click()
    page.get_by_role("button", name="Add a rarity").click()
    page.get_by_label("Name of rarity 5").fill("Mythic")
    save(page, "Saved.")
    page.get_by_role("link", name="Details").click()
    page.get_by_label("Author").fill("Ann")
    save(page, "Saved.")
    saved = tomllib.loads(collection_file(live, "demo"))
    assert saved["author"] == "Ann"
    assert list(saved["rarities"]) == ["uncommon", "common", "rare", "epic", "mythic"]

    # A pack nobody could open is refused, with the reason.
    open_catalog(live, page, "/demo/new/pack")
    page.get_by_label("Name", exact=True).fill("Guns")
    page.get_by_label("Weight of 1 cards").fill("-1")
    page.get_by_role("button", name="Create").click()
    expect(page.get_by_role("alert")).to_contain_text("weights must not be negative")
    assert tomllib.loads(collection_file(live, "demo")) == saved
    page.get_by_label("Weight of 1 cards").fill("3")
    page.get_by_label("Number of cards").fill("2")
    page.get_by_role("button", name="Add this number of cards").click()
    page.get_by_label("Which cards").select_option("some")
    page.get_by_label("Every Weapon").check()
    save(page, "Guns was created.")
    expect(page.get_by_role("region", name="Reward")).to_be_visible()
    pack = tomllib.loads(collection_file(live, "demo"))["packs"][-1]
    assert (pack["id"], pack["amounts"], pack["kinds"]) == ("guns", {"1": 3, "2": 1}, ["weapon"])


PIXEL = b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def test_sprites_are_set_and_removed_again(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/cards/gunslinger")
    page.get_by_label("Upload: Sprite: hat").set_input_files(
        {"name": "Hat.png", "mimeType": "image/png", "buffer": PIXEL}
    )
    hat = page.get_by_label("Sprite: hat", exact=True)
    expect(hat).to_have_value("images/hat.png")
    page.get_by_label("Sprite: hand", exact=True).select_option("images/hat.png")
    save(page, "Gunslinger was saved.")
    sprite = {"hand": "images/hat.png", "hat": "images/hat.png"}
    assert saved_card(live, "gunslinger")["sprite"] == sprite
    hat.select_option("No hat")
    save(page, "Gunslinger was saved.")
    expect(page.get_by_text("Unsaved changes", exact=True)).to_have_count(0)
    assert "hat" not in saved_card(live, "gunslinger")["sprite"]

    open_catalog(live, page, "/demo/cards/pocket_pistol")
    held = page.get_by_label("In the hands", exact=True)
    expect(held.locator("option").first).to_have_text("Default of its type")
    held.select_option("images/hat.png")
    save(page, "Pocket Pistol was saved.")
    assert saved_card(live, "pocket_pistol")["held_image"] == "images/hat.png"


def test_a_collection_is_exported_imported_and_removed(live: RunningSystem, page: Page):
    open_catalog(live, page, "/demo/cards/pocket_pistol")
    status = page.get_by_role("status")

    # An uploaded image shows on the card.
    page.get_by_label("Upload: Image").set_input_files(
        {"name": "Pistol.png", "mimeType": "image/png", "buffer": PIXEL}
    )
    preview = page.locator(".fields img.preview")
    expect(preview).to_have_attribute("src", re.compile(r"/demo/images/pistol\.png$"))
    assert preview.evaluate("image => image.decode().then(() => image.naturalWidth)") == 1
    page.get_by_role("button", name="Save", exact=True).click()
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()

    # The demo has no credits: the page says so before the download.
    page.get_by_role("link", name="Details").click()
    page.get_by_role("button", name="Export", exact=True).click()
    expect(page.get_by_text("No license")).to_be_visible()
    with page.expect_download() as download:
        page.get_by_role("link", name="Download anyway").click()
    file = live.config.parent / "demo.zip"
    download.value.save_as(file)

    page.get_by_role("link", name="Collections").click()
    page.get_by_text("Import a collection").click()
    page.get_by_label("Collection file").set_input_files(file)
    shown = page.get_by_role("region", name="Import preview")
    expect(shown.get_by_text("You already have a collection demo")).to_be_visible()
    expect(shown.get_by_text("The cards are the same.")).to_be_visible()
    shown.get_by_label("Other id").fill("copy")
    shown.get_by_role("button", name="Use this id instead").click()
    expect(shown.locator("img.preview")).to_have_count(1)
    shown.get_by_role("button", name="Install as copy").click()
    expect(status).to_contain_text("was installed")
    settings = live.config / "features" / "cards.toml"
    assert tomllib.loads(settings.read_text("utf-8"))["settings"]["collections"] == ["demo", "copy"]

    open_catalog(live, page, "/copy/details")
    page.once("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Disable", exact=True).click()
    expect(page.get_by_text("Not enabled: its cards")).to_be_visible()
    assert tomllib.loads(settings.read_text("utf-8"))["settings"]["collections"] == ["demo"]

    messages: list[str] = []

    def accept(dialog: Dialog) -> None:
        messages.append(dialog.message)
        dialog.accept()

    page.once("dialog", accept)
    page.get_by_role("button", name="Remove collection").click()
    expect(status).to_contain_text("was removed")
    assert "not deleted" in messages[0]
    collections = live.data / "cards" / "collections"
    assert [folder.name for folder in collections.iterdir()] == ["demo"]


@pytest.mark.parametrize("live", ["no cards"], indirect=True)
def test_from_no_cards_to_a_playable_collection(live: RunningSystem, page: Page):
    open_catalog(live, page)
    expect(page.get_by_text("Nobody can play yet")).to_be_visible()
    page.goto(f"{live.player_url}/f/cards/")
    expect(page.get_by_text("The card game isn't set up yet.")).to_be_visible()

    open_catalog(live, page)
    page.get_by_text("New collection").click()
    page.get_by_label("Collection name").fill("My cards")
    expect(page.get_by_label("Collection id")).to_have_value("my_cards")
    page.get_by_label("Collection id").fill("mine")
    page.get_by_role("button", name="Create").click()
    expect(page.get_by_role("heading", name="My cards")).to_be_visible()
    page.get_by_role("navigation", name="New card").get_by_role("link", name="Character").click()
    page.get_by_label("Name", exact=True).fill("Rookie")
    save(page, "Rookie was created.")
    expect(page.get_by_text("Saved changes aren't running yet")).to_be_visible()

    page.get_by_role("link", name="Setup: Trading card game").click()
    expect(page.get_by_text("Still missing in the enabled collections: a pack.")).to_be_visible()

    page.goto(live.manager_url)
    link = page.get_by_role("link", name="Open Player page")
    before = link.get_attribute("href") or ""
    page.get_by_role("button", name="Restart").first.click()
    # Restarted once the link has a new port. It is 0 until the server has bound one, and an
    # open page only hears of that with the next update.
    player_url = before
    deadline = time.monotonic() + TIMEOUT_S
    while player_url == before or ":0/" in player_url:
        assert time.monotonic() < deadline, "the system didn't restart"
        page.wait_for_timeout(100)
        page.reload()
        player_url = link.get_attribute("href") or before
    page.goto(f"{player_url}f/cards/")
    expect(page.get_by_role("heading", name="Rookie")).to_be_visible()
