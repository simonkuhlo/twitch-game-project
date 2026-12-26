"""The cards page in a real browser: its tabs, equipping cards, and the inventory."""

import asyncio
import os
import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import Dialog, Locator, Page, expect, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from starlette.middleware.base import RequestResponseEndpoint

import tg_feature_cards
from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.player_api import player_router
from tg_runtime import EmbeddedServer, FeatureStorage, PageFiles
from tg_runtime.webserver import mount_kit

pytestmark = pytest.mark.browser

FEATURE = Path(tg_feature_cards.__file__).parent
ALICE = Viewer(id="1", login="alice", display_name="Alice")

# Stands in for the game host's player.js (features don't import services): no login, no header.
PLAYER_JS = """
import { html } from "/static/common/kit.js";
export * from "/static/common/kit.js";
export const Page = ({ children }) => html`<div>${children}</div>`;
"""

# The parts of its player.css that decide how much fits on a card.
PLAYER_CSS = "* { box-sizing: border-box; } body { font: 16px/1.55 Georgia, serif; }"


@pytest.fixture
def game(demo_game: CardsGame) -> CardsGame:
    """The demo cards; one weapon also has a description and takes two slots."""
    cards = [
        card.model_copy(update={"description": "Found in an attic.", "size": 2})
        if card.id == "heirloom_rifle"
        else card
        for card in demo_game.cards
    ]
    return demo_game.model_copy(update={"cards": cards})


type Serve = Callable[..., str]


@pytest.fixture
def serve(game: CardsGame, tmp_path: Path) -> Iterator[Serve]:
    """``serve("longbow", ...)``: the cards page of a player who owns these cards (none named:
    every card once), on a free port in its own thread. Returns its URL, without a last ``/``."""
    stop = threading.Event()
    threads: list[threading.Thread] = []

    def start(*owned: str) -> str:
        ports: list[int] = []
        ready = threading.Event()
        cards = [game.card_by_id[card_id] for card_id in owned] or list(game.cards)

        async def run() -> None:
            storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
            await storage.run(lambda db: store.receive_cards(db, game, ALICE, cards, equip=False))
            async with EmbeddedServer(
                _app(game, storage), host="127.0.0.1", port=0, graceful_timeout=1
            ) as server:
                assert server.port is not None
                ports.append(server.port)
                ready.set()
                await asyncio.to_thread(stop.wait)
            await storage.close()

        threads.append(threading.Thread(target=lambda: asyncio.run(run())))
        threads[-1].start()
        assert ready.wait(10)
        return f"http://127.0.0.1:{ports[0]}/f/cards"

    yield start
    stop.set()
    for thread in threads:
        thread.join(10)


def _app(game: CardsGame, storage: FeatureStorage) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        request.state.viewer = ALICE
        return await call_next(request)

    @app.get("/static/player.js")
    async def player_js() -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response(PLAYER_JS, media_type="text/javascript")

    @app.get("/static/player.css")
    async def player_css() -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response(PLAYER_CSS, media_type="text/css")

    mount_kit(app)
    app.include_router(player_router(game, storage), prefix="/f/cards/api")
    app.mount("/f/cards/assets", StaticFiles(directory=FEATURE / "assets"))
    app.mount("/f/cards", PageFiles(FEATURE / "pages"))
    return app


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error) and not os.environ.get("CI"):
                pytest.skip("run `uv run playwright install chromium` once")
            raise
        yield browser.new_page(viewport={"width": 1280, "height": 800})
        browser.close()


def tile(page: Page, name: str) -> Locator:
    """A card in the picker."""
    return page.locator(".picker").get_by_role("group", name=name, exact=True)


def row(page: Page, name: str) -> Locator:
    return page.locator(".slots-pane").get_by_role("group", name=name, exact=True)


def names(row: Locator) -> Locator:
    return row.locator(".card-name")


def drag(page: Page, handle: Locator, target: Locator) -> None:
    handle.hover()
    page.mouse.down()
    target.hover()
    page.mouse.up()


def test_every_tab_has_an_address(serve: Serve, page: Page):
    url = serve()
    page.goto(f"{url}/")
    expect(page).to_have_url(f"{url}/loadout/gunslinger")
    page.get_by_role("link", name="Inventory").click()
    page.get_by_label("Rarity").select_option("rare")
    expect(page).to_have_url(f"{url}/inventory?rarity=rare")
    page.reload()
    expect(page.get_by_label("Rarity")).to_have_value("rare")
    page.get_by_role("link", name="Duels").click()
    expect(page.get_by_text("No duels yet.")).to_be_visible()
    page.go_back()
    expect(page.get_by_label("Rarity")).to_have_value("rare")
    page.goto(f"{url}/nothing")
    expect(page.get_by_text("There is no such page.")).to_be_visible()


def test_cards_are_equipped_reordered_and_saved_by_click(serve: Serve, page: Page):
    page.goto(serve("longbow", "pocket_pistol", "quick_hand"))
    weapons = row(page, "Weapons")
    status = page.get_by_role("status")
    expect(status).to_have_text("All changes saved")
    expect(tile(page, "Quick Hand")).to_have_count(0)  # no weapon

    tile(page, "Longbow").get_by_role("button", name="Equip").click()
    tile(page, "Pocket Pistol").locator(".tile-face").click()
    expect(names(weapons)).to_have_text(["Longbow", "Pocket Pistol"])
    expect(tile(page, "Longbow")).to_contain_text("Your only copy is already here")
    weapons.get_by_role("button", name="Move Longbow back").click()
    expect(names(weapons)).to_have_text(["Pocket Pistol", "Longbow"])
    expect(status).to_have_text("Unsaved changes")

    page.get_by_role("button", name="Save").click()
    expect(status).to_have_text("All changes saved")
    page.reload()
    expect(names(weapons)).to_have_text(["Pocket Pistol", "Longbow"])
    weapons.get_by_role("button", name="Remove Longbow").click()
    expect(names(weapons)).to_have_text(["Pocket Pistol"])
    page.get_by_role("button", name="Undo").click()
    expect(names(weapons)).to_have_text(["Pocket Pistol", "Longbow"])


def test_cards_that_dont_fit_say_why_and_can_replace_or_move(serve: Serve, page: Page):
    page.goto(serve("longbow", "pocket_pistol", "golden_revolver", "heirloom_rifle"))
    weapons, universal = row(page, "Weapons"), row(page, "Universal")
    for name in ("Longbow", "Pocket Pistol"):
        tile(page, name).get_by_role("button", name="Equip").click()
    rifle = tile(page, "Heirloom Rifle")
    expect(rifle).to_contain_text("Needs 2 slots, 1 free")
    rifle.get_by_label("Replace with Heirloom Rifle").select_option("Longbow")
    expect(names(weapons)).to_have_text(["Heirloom Rifle", "Pocket Pistol"])

    universal.get_by_role("button", name="Universal").click()
    expect(page.get_by_role("heading", name="Cards for Universal")).to_be_visible()
    expect(tile(page, "Heirloom Rifle")).to_contain_text("Needs 2 slots, Universal has 1")
    expect(tile(page, "Pocket Pistol")).to_contain_text("Your only copy is in Weapons")
    tile(page, "Pocket Pistol").get_by_role("button", name="Move here").click()
    expect(names(universal)).to_have_text(["Pocket Pistol"])
    expect(names(weapons)).to_have_text(["Heirloom Rifle"])


def test_cards_are_dragged_into_any_row_and_back_out(serve: Serve, page: Page):
    page.goto(serve("longbow", "pocket_pistol"))
    weapons, universal = row(page, "Weapons"), row(page, "Universal")
    drag(page, tile(page, "Longbow").locator(".tile-face"), weapons.locator(".empty-slot").first)
    expect(names(weapons)).to_have_text(["Longbow"])
    drag(page, weapons.locator(".card-face"), universal.locator(".empty-slot"))
    expect(names(universal)).to_have_text(["Longbow"])
    expect(names(weapons)).to_have_count(0)
    drag(page, universal.locator(".card-face"), page.locator(".picker h2"))
    expect(names(universal)).to_have_count(0)
    # A drag that ends where it began is no click.
    face = tile(page, "Longbow").locator(".tile-face")
    face.hover()
    page.mouse.down()
    page.mouse.move(0, 0)
    face.hover()
    page.mouse.up()
    expect(page.get_by_role("status")).to_have_text("All changes saved")


def test_another_characters_loadout_is_edited_without_playing_them(serve: Serve, page: Page):
    url = serve("longbow", "sharpshooter")
    answers = [False, True]
    asked: list[str] = []

    def answer(dialog: Dialog) -> None:
        asked.append(dialog.message)
        if answers.pop(0):
            dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", answer)
    page.goto(url)
    tile(page, "Longbow").get_by_role("button", name="Equip").click()
    characters = page.get_by_role("navigation", name="Characters")
    characters.get_by_role("link", name="Sharpshooter").click()
    expect(names(row(page, "Weapons"))).to_have_text(["Longbow"])  # stayed
    characters.get_by_role("link", name="Sharpshooter").click()
    expect(page).to_have_url(f"{url}/loadout/sharpshooter")
    assert asked == ["Discard the changes to Gunslinger's loadout?"] * 2

    tile(page, "Longbow").get_by_role("button", name="Equip").click()
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_role("status")).to_have_text("All changes saved")
    expect(characters.get_by_role("link", name="Gunslinger")).to_contain_text("Active")
    page.get_by_role("button", name="Play as Sharpshooter").click()
    expect(characters.get_by_role("link", name="Sharpshooter")).to_contain_text("Active")


def test_the_slots_stay_in_view_next_to_the_cards(serve: Serve, page: Page):
    page.goto(serve())
    row(page, "Universal").get_by_role("button", name="Universal").click()
    last = page.locator(".picker .tile").last
    last.scroll_into_view_if_needed()
    assert page.evaluate("window.scrollY") > 0, "there is something to scroll"
    expect(row(page, "Weapons").locator(".empty-slot").first).to_be_in_viewport()
    expect(page.get_by_role("button", name="Save")).to_be_in_viewport()


def test_on_a_phone_the_picker_opens_over_the_page(serve: Serve, page: Page):
    page.set_viewport_size({"width": 375, "height": 700})
    page.goto(serve("longbow", "quick_hand"))
    sheet = page.get_by_role("dialog")
    weapons = row(page, "Weapons")
    expect(weapons).to_be_visible()
    expect(sheet).to_have_count(0)

    weapons.get_by_role("button", name="Weapons").click()
    expect(sheet).to_be_visible()
    sheet.get_by_role("button", name="Equip").click()
    expect(names(sheet.locator(".sheet-head"))).to_have_text(["Longbow"])
    page.go_back()
    expect(sheet).to_have_count(0)
    expect(names(weapons)).to_have_text(["Longbow"])

    row(page, "Passives").get_by_role("button", name="Passives").click()
    sheet.get_by_role("button", name="Done").click()
    expect(sheet).to_have_count(0)
    page.get_by_role("button", name="Save").click()
    expect(page.get_by_role("status")).to_have_text("All changes saved")
    width = page.evaluate("document.documentElement.scrollWidth")
    assert width <= 375, "nothing sticks out"


def test_the_inventory_is_searched_and_shows_what_is_missing(
    serve: Serve, page: Page, game: CardsGame
):
    page.goto(f"{serve('longbow', 'longbow', 'heirloom_rifle', 'quick_hand')}/inventory")
    owned = page.locator("button.tile")
    silhouettes = page.locator(".silhouette")
    expect(page.get_by_text(f"3 of {len(game.usable_by_id)} cards found")).to_be_visible()
    expect(owned).to_have_count(3)
    expect(silhouettes).to_have_count(len(game.usable_by_id) - 3)
    expect(owned.filter(has_text="Longbow")).to_contain_text("\u00d72")

    page.get_by_label("Kind").select_option("character")
    expect(owned).to_have_count(0)
    expect(silhouettes).to_have_count(sum(c.kind == "character" for c in game.cards))
    page.get_by_role("button", name="Clear").click()
    page.get_by_label("Size").select_option("2")
    expect(owned).to_have_count(1)
    expect(silhouettes).to_have_count(0)
    page.get_by_role("button", name="Clear").click()
    page.get_by_placeholder("Search cards").fill("longb")
    expect(owned).to_have_count(1)
    page.get_by_role("button", name="Clear").click()
    page.get_by_label("Show").select_option("owned")
    expect(silhouettes).to_have_count(0)


def test_the_details_have_a_page_for_everything_the_card_has(serve: Serve, page: Page):
    page.goto(f"{serve()}/inventory")
    dialog = page.get_by_role("dialog")
    details, tabs = dialog.locator(".card-details"), dialog.locator(".card-tabs button")

    def open_card(name: str) -> None:
        page.locator("button.tile").filter(has=page.get_by_text(name, exact=True)).click()

    open_card("Heirloom Rifle")
    expect(tabs).to_have_text(["Stats", "Passive", "Info"])
    expect(details).to_contain_text("Damage")
    dialog.get_by_role("button", name="Passive").click()
    expect(details).to_contain_text("A miss resets it.")
    expect(details).not_to_contain_text("Damage")
    dialog.get_by_role("button", name="Info").click()
    expect(details).to_have_text("Found in an attic.")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    heights: set[int] = set()
    for name, labels in (
        ("Duelist", ["Stats", "Passive"]),
        ("Longbow", ["Stats"]),
        ("Quick Hand", ["Info"]),
        ("Field Dressing", ["Info", "Use"]),
        ("Dynamite", ["Info", "Use", "Passive"]),
    ):
        open_card(name)
        expect(tabs).to_have_text(labels)
        heights.add(dialog.locator(".card-face").evaluate("(face) => face.offsetHeight"))
        if "Stats" in labels:
            hidden = details.evaluate("(all) => all.scrollHeight - all.clientHeight")
            assert hidden <= 0, "all stats are visible"
        if name == "Field Dressing":
            expect(details).to_have_text("Bandages for 25 health.")
            dialog.get_by_role("button", name="Use", exact=True).click()
            for text in ("3s", "Below 60% health", "At most 2x per fight"):
                expect(details).to_contain_text(text)
        dialog.get_by_role("button", name="Close").click()
        expect(dialog).to_have_count(0)
    assert len(heights) == 1
