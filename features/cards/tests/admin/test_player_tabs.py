"""The tabs of a player in the admin area, in a real browser."""

import asyncio
import os
import random
import threading
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Route, expect, sync_playwright

import tg_feature_cards
from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.admin import admin_router
from tg_runtime import Admin, EmbeddedServer, FeatureStorage
from tg_runtime.webserver import mount_kit

pytestmark = pytest.mark.browser

FEATURE = Path(tg_feature_cards.__file__).parent
ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob", display_name="Bob")

# Stands in for the game host's admin page (features don't import services).
INDEX = """<!doctype html><div id="app" class="admin-content"></div><script type="module">
import { html, render } from "/static/common/kit.js";
const { PlayerTab } = await import(`/f/cards/player/${location.pathname.slice(1)}.js`);
const player = { id: "1", login: "alice", display_name: "Alice" };
render(html`<${PlayerTab} player=${player} base=${location.pathname} />`, document.getElementById("app"));
</script>"""  # noqa: E501


def make_app(game: CardsGame, storage: FeatureStorage) -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def log_in(  # pyright: ignore[reportUnusedFunction]
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request.state.viewer = BOB
        request.state.admin = Admin(login=request.state.viewer.login, viewer=request.state.viewer)
        return await call_next(request)

    @app.get("/static/player.js")
    async def player_js() -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response('export * from "/static/common/kit.js";', media_type="text/javascript")

    mount_kit(app)
    app.include_router(admin_router(game, storage, random.Random(1)), prefix="/f/cards/api/admin")
    app.mount("/f/cards/assets", StaticFiles(directory=FEATURE / "assets"))
    app.mount("/f/cards", StaticFiles(directory=FEATURE / "pages"))

    @app.get("/{tab}")
    async def index(tab: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response(INDEX, media_type="text/html")

    return app


@pytest.fixture
def url(demo_game: CardsGame, tmp_path: Path) -> Iterator[str]:
    """Alice has a few cards and won a duel against Bob."""
    ports: list[int] = []
    ready, stop = threading.Event(), threading.Event()
    cards = [demo_game.card_by_id[i] for i in ("longbow", "longbow", "fanning", "sharpshooter")]
    duel = store.DuelRecord(
        fought_at="2026-12-01T10:00:00+00:00",
        seed=1,
        player_a=ALICE.id,
        player_b=BOB.id,
        character_a="gunslinger",
        character_b="gunslinger",
        winner=ALICE.id,
        duration=12.5,
    )

    async def serve() -> None:
        storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
        await storage.run(lambda db: store.receive_cards(db, demo_game, ALICE, cards, equip=True))
        await storage.run(lambda db: store.upsert_player(db, BOB))
        await storage.run(lambda db: store.record_duel(db, duel))
        app = make_app(demo_game, storage)
        async with EmbeddedServer(app, host="127.0.0.1", port=0, graceful_timeout=1) as server:
            assert server.port is not None
            ports.append(server.port)
            ready.set()
            await asyncio.to_thread(stop.wait)
        await storage.close()

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    try:
        assert ready.wait(10)
        yield f"http://127.0.0.1:{ports[0]}"
    finally:
        stop.set()
        thread.join(10)


@pytest.fixture
def page() -> Iterator[Page]:
    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch()
        except PlaywrightError as error:
            if "Executable doesn't exist" in str(error) and not os.environ.get("CI"):
                pytest.skip("run `uv run playwright install chromium` once")
            raise
        page = browser.new_page()
        page.on("dialog", lambda dialog: dialog.accept())
        yield page
        browser.close()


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

    page.route(f"**/api/admin/players/{ALICE.id}", enlarge)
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
