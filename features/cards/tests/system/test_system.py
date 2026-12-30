"""The cards feature in a running system: player page, guided setup, and what the admin area does
on the overlay."""

import re
import tomllib
import zipfile

import pytest
from playwright.sync_api import Locator, Page, expect

from tg_feature_cards.demo import FILES
from tg_runtime.testing import RunningSystem

pytestmark = pytest.mark.browser


@pytest.mark.usefixtures("logged_in")
def test_a_new_player_sees_the_default_character(live: RunningSystem, page: Page):
    page.goto(f"{live.player_url}/f/cards/")
    # A new player only has the default character, so there is no character choice yet.
    expect(page).to_have_url(re.compile(r"/f/cards/loadout/demo%2Fgunslinger$"))
    expect(page.get_by_role("heading", name="Gunslinger")).to_be_visible()
    expect(page.get_by_role("navigation", name="Characters")).to_have_count(0)
    page.reload()  # the server answers the address with the same page
    expect(page.get_by_role("heading", name="Gunslinger")).to_be_visible()


@pytest.mark.parametrize("live", ["no cards, same port"], indirect=True)
def test_the_cards_setup_from_nothing_to_an_opened_pack(live: RunningSystem, page: Page):
    """From the manager and without a login, with a collection to import."""
    demo = FILES / "collections" / "demo"
    file = live.config.parent / "shared.zip"
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("export.toml", 'format = 1\nid = "shared"\n')
        archive.write(demo / "collection.toml", "collection.toml")

    page.goto(f"{live.manager_url}/setup#features")
    expect(page.locator(".setup-step .status")).to_contain_text(
        "Setup: Trading card game: not done yet"
    )
    with page.expect_popup() as popup:
        page.locator(".setup-step").get_by_role("button", name="Start").click()
    cards = popup.value
    errors: list[str] = []
    cards.on("pageerror", lambda error: errors.append(str(error)))
    expect(cards).to_have_url(f"{live.player_url}/admin/setup/cards")
    expect(cards.locator(".who")).to_have_text("This computer")

    # 1. The first step says that there are no cards and offers the import.
    expect(cards.get_by_text("comes without any cards")).to_be_visible()
    cards.get_by_label("Collection file").set_input_files(file)
    cards.get_by_role("button", name="Install as shared").click()
    expect(cards.get_by_text("Demo was installed.")).to_be_visible()
    cards.get_by_role("button", name="Restart now").click()
    expect(cards.get_by_text("You have cards to play with.")).to_be_visible(timeout=20_000)
    expect(cards.get_by_role("link", name="Simulators")).to_be_visible()  # new in the menu
    expect(page.locator(".setup-step .status")).to_contain_text("ready")  # the manager noticed
    cards.get_by_role("button", name="Next").click()

    # 2. A reward. The restart asks first, because now somebody could be playing.
    cards.locator(".setup-step select").select_option("shared/armory")
    expect(cards.get_by_label("Title")).to_have_value("Open Armory Pack")
    cards.get_by_label("Title").fill("Guns!")
    cards.get_by_label("Cost in channel points").fill("750")
    cards.get_by_role("button", name="Save reward").click()
    cards.once("dialog", lambda dialog: dialog.accept())
    cards.get_by_role("button", name="Restart now").click()
    expect(cards.get_by_text("Redeemable: Armory Pack (750 points)")).to_be_visible(timeout=20_000)
    saved = tomllib.loads((live.config / "features" / "cards.toml").read_text("utf-8"))
    assert saved["settings"]["collections"] == ["shared"]
    [reward] = saved["actions"]["open_pack"]["triggers"]
    assert (reward["title"], reward["cost"]) == ("Guns!", 750)
    assert reward["args"] == {"pack": "shared/armory"}
    cards.get_by_role("button", name="Next").click()

    # 3. The test pack shows on the overlay. (Its port changes with every restart here.)
    state = page.evaluate("fetch('/api/state').then(r => r.json())")
    overlay = page.context.new_page()
    overlay.goto(next(ui["url"] for ui in state["web_uis"] if ui["name"] == "Overlay"))
    page.wait_for_function("fetch('/api/state').then(r => r.json()).then(s => s.overlay_pages > 0)")
    cards.get_by_role("button", name="Open a test pack", exact=True).click()
    expect(cards.get_by_text("The card game is set up.")).to_be_visible()
    expect(overlay.locator(".cards-opened")).to_be_visible()
    assert errors == []


@pytest.mark.usefixtures("logged_in")
def test_replay_settings_are_tried_on_the_overlay_and_saved(live: RunningSystem, page: Page):
    overlay = page.context.new_page()
    problems: list[str] = []
    overlay.on("pageerror", lambda error: problems.append(str(error)))
    overlay.on("console", lambda msg: problems.append(msg.text) if msg.type == "error" else None)
    with overlay.expect_websocket() as socket:
        overlay.goto(f"{live.overlay_url}/o/cards/combat")
    assert socket.value.url.endswith("/ws/cards/combat")

    def field(path: str) -> Locator:
        return page.locator(f".field[data-path='{path}']")

    page.goto(f"{live.player_url}/admin")
    page.get_by_role("link", name="Simulators").click()
    page.get_by_role("link", name="Duel replay").click()
    page.get_by_text("Replay settings").click()
    field('["usual_rate"]').get_by_role("combobox").select_option('"lasting"')
    play = page.get_by_role("button", name="Play on overlay").last
    save = page.get_by_role("button", name="Save for real duels")
    config = live.config / "features" / "cards.toml"

    left = page.locator(".side").first
    left.get_by_role("button", name="Add random fighter").click()
    expect(left.locator(".contender")).to_have_count(2)
    page.get_by_role("button", name="Randomize everyone").click()
    expect(page.locator(".contender").filter(has_text="No cards")).to_have_count(0)

    play.click()
    duel = overlay.locator(".duel")
    expect(duel).to_have_attribute("data-layout", "compact")
    expect(duel.locator(".duel-name")).to_have_text(["Fighter 1", "Fighter 3", "Fighter 2"])
    # Scaled to the size of the page, whatever it is.
    box, size = duel.locator(".duel-scene").bounding_box(), overlay.viewport_size
    assert box is not None
    assert size is not None
    screen = min(size["width"] / 1920, size["height"] / 1080)
    assert box["width"] == pytest.approx(1300 * screen, abs=1)  # pyright: ignore[reportUnknownMemberType]
    assert "usual_rate" not in config.read_text(encoding="utf-8"), "only tried out"

    field('["speed"]').get_by_role("spinbutton").fill("0")
    save.click()
    expect(field('["speed"]').locator(".field-error")).to_contain_text("greater than 0")
    field('["speed"]').get_by_role("spinbutton").fill("1")
    save.click()
    expect(page.get_by_text("Real duels use it after a restart")).to_be_visible()
    assert 'usual_rate = "lasting"' in config.read_text(encoding="utf-8")
    assert problems == []


@pytest.mark.usefixtures("logged_in")
@pytest.mark.parametrize("live", ["starter weapon"], indirect=True)
def test_a_boss_fight_is_controlled_from_the_admin_area(live: RunningSystem, page: Page):
    overlay = page.context.new_page()
    overlay.goto(f"{live.overlay_url}/o/cards/combat")
    headline = overlay.locator(".boss-fight h1")
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(f"{live.player_url}/admin")
    page.get_by_role("link", name="Boss fight", exact=True).click()
    pill = page.locator(".pill")

    page.get_by_role("button", name="Open sign-up").click()
    expect(headline).to_contain_text("Join the fight")
    live.trigger("cards.join_boss_fight", "Ann")
    expect(page.locator(".data-table tbody tr")).to_contain_text("Ann")
    page.get_by_role("button", name="Pause").click()
    expect(pill).to_have_text("Sign-up is open (paused)")
    expect(headline).to_have_text("Paused")
    expect(overlay.locator(".boss-fight .timer.paused")).to_be_visible()

    page.get_by_role("button", name="Start now").click()  # goes on, too
    expect(headline).to_have_text("Fight!")
    page.get_by_role("button", name="Pause").click()
    expect(headline).to_have_text("Paused")
    page.wait_for_timeout(700)  # until the overlay has caught up with the pause
    health = overlay.locator(".boss-fight .boss .health")
    stopped = (health.inner_text(), overlay.locator(".timer").inner_text())
    page.wait_for_timeout(1500)
    assert (health.inner_text(), overlay.locator(".timer").inner_text()) == stopped
    page.get_by_role("button", name="Continue").click()
    expect(headline).to_have_text("Fight!")

    page.get_by_role("button", name="Cancel fight").click()
    expect(headline).to_have_text("The fight is cancelled")
    expect(pill).to_have_text("No boss fight", timeout=15_000)
    expect(overlay.locator(".boss-fight")).to_have_count(0)
    expect(page.get_by_role("button", name="Open sign-up")).to_be_enabled()
