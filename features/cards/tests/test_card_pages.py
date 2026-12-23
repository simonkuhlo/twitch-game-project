"""The detailed cards of the player page in a real browser: their pages, and dragging them."""

import asyncio
import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, expect, sync_playwright
from starlette.middleware.base import RequestResponseEndpoint

import tg_feature_cards
from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.player_api import player_router
from tg_runtime import EmbeddedServer, FeatureStorage
from tg_runtime.webserver import mount_kit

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
    """The demo cards; one weapon also has a description."""
    cards = [
        card.model_copy(update={"description": "Found in an attic."})
        if card.id == "heirloom_rifle"
        else card
        for card in demo_game.cards
    ]
    return demo_game.model_copy(update={"cards": cards})


@pytest.fixture
def cards_url(game: CardsGame, tmp_path: Path) -> Iterator[str]:
    """The cards page of a player who owns every card, on a free port in its own thread."""
    ports: list[int] = []
    ready, stop = threading.Event(), threading.Event()

    async def serve() -> None:
        storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
        await storage.run(
            lambda db: store.receive_cards(db, game, ALICE, list(game.cards), equip=False)
        )
        async with EmbeddedServer(
            _app(game, storage), host="127.0.0.1", port=0, graceful_timeout=1
        ) as server:
            assert server.port is not None
            ports.append(server.port)
            ready.set()
            await asyncio.to_thread(stop.wait)
        await storage.close()

    thread = threading.Thread(target=lambda: asyncio.run(serve()))
    thread.start()
    try:
        assert ready.wait(10)
        yield f"http://127.0.0.1:{ports[0]}/f/cards/"
    finally:
        stop.set()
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
    app.mount("/f/cards", StaticFiles(directory=FEATURE / "pages", html=True))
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
        yield browser.new_page(viewport={"width": 1200, "height": 2400})
        browser.close()


def entry(page: Page, game: CardsGame, card_id: str) -> Locator:
    name = page.get_by_text(game.card_by_id[card_id].name, exact=True)
    return page.locator(".collection .entry").filter(has=name)


@pytest.mark.browser
def test_the_details_have_a_page_for_everything_the_card_has(
    cards_url: str, page: Page, game: CardsGame
):
    page.goto(cards_url)
    rifle = entry(page, game, "heirloom_rifle")
    details = rifle.locator(".card-details")
    expect(rifle.locator(".card-tabs button")).to_have_text(["Stats", "Passive", "Info"])
    expect(details).to_contain_text("Damage")

    rifle.get_by_role("button", name="Passive").click()
    expect(details).to_contain_text("A miss resets it.")
    expect(details).not_to_contain_text("Damage")
    rifle.get_by_role("button", name="Info").click()
    expect(details).to_have_text("Found in an attic.")

    duelist = entry(page, game, "duelist")
    expect(duelist.locator(".card-tabs button")).to_have_text(["Stats", "Passive"])
    for single in ("longbow", "quick_hand"):
        expect(entry(page, game, single).locator(".card-face")).to_be_visible()
        expect(entry(page, game, single).locator(".card-tabs")).to_have_count(0)


@pytest.mark.browser
def test_all_cards_are_equally_high_and_show_all_their_stats(cards_url: str, page: Page):
    page.goto(cards_url)
    expect(page.locator(".collection .card-stats").first).to_be_visible()
    heights = page.locator(".collection .card-face").evaluate_all(
        "faces => faces.map((face) => face.offsetHeight)"
    )
    assert len(set(heights)) == 1
    hidden = page.locator(".collection .card-details:has(.card-stats)").evaluate_all(
        "all => all.map((details) => details.scrollHeight - details.clientHeight)"
    )
    assert max(hidden) <= 0


@pytest.mark.browser
def test_a_card_is_dragged_by_its_details_but_not_by_its_tabs(
    cards_url: str, page: Page, game: CardsGame
):
    page.goto(cards_url)
    rifle = entry(page, game, "heirloom_rifle")
    slot = page.locator(".empty-slot").first
    equipped = page.locator(".cell .card-face")

    def drag(handle: Locator) -> None:
        handle.hover()
        page.mouse.down()
        slot.hover()
        page.mouse.up()

    expect(slot).to_be_visible()
    drag(rifle.get_by_role("button", name="Passive"))
    expect(equipped).to_have_count(0)
    drag(rifle.locator(".card-details"))
    expect(equipped).to_have_count(1)
