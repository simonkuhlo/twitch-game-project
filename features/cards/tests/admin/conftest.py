"""The admin API, behind a stand-in for the web server that logs in an admin, and the admin
pages in a real browser (``url``, ``page``)."""

import asyncio
import os
import random
import threading
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterator, Sequence
from pathlib import Path

import httpx2
import pytest
from fastapi import APIRouter, FastAPI, Request, Response
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

import tg_feature_cards
from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.admin import admin_router
from tg_feature_cards.domain.combat import Combatant, CombatResult
from tg_feature_cards.duels.replay import ReplaySettings
from tg_runtime import Admin, EmbeddedServer, FeatureStorage
from tg_runtime.webserver import mount_kit

FEATURE = Path(tg_feature_cards.__file__).parent
ADMIN = Viewer(id="9", login="boss", display_name="Boss")
PLAYERS = (
    Viewer(id="1", login="alice", display_name="Alice"),
    Viewer(id="2", login="bob_99", display_name="Bobby"),
)


@pytest.fixture
def settings(demo_game: CardsGame) -> CardsGame:
    return demo_game


@pytest.fixture
async def storage(tmp_path: Path) -> AsyncGenerator[FeatureStorage]:
    storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
    await storage.run(lambda db: [store.upsert_player(db, v) for v in PLAYERS])
    yield storage
    await storage.close()


@pytest.fixture
async def serve() -> AsyncGenerator[Callable[[APIRouter], httpx2.AsyncClient]]:
    """Serves an admin router under ``/admin``."""
    clients: list[httpx2.AsyncClient] = []

    def start(router: APIRouter) -> httpx2.AsyncClient:
        app = FastAPI()

        @app.middleware("http")
        async def log_in(  # pyright: ignore[reportUnusedFunction]
            request: Request, call_next: Callable[[Request], Awaitable[Response]]
        ) -> Response:
            # What the game host's server does for admins (it also refuses everyone else).
            request.state.viewer = ADMIN
            request.state.admin = Admin(
                login=request.state.viewer.login, viewer=request.state.viewer
            )
            return await call_next(request)

        app.include_router(router, prefix="/admin")
        transport = httpx2.ASGITransport(app=app)
        clients.append(httpx2.AsyncClient(transport=transport, base_url="http://test"))
        return clients[-1]

    yield start
    for client in clients:
        await client.aclose()


@pytest.fixture
def client(
    settings: CardsGame,
    storage: FeatureStorage,
    serve: Callable[[APIRouter], httpx2.AsyncClient],
) -> httpx2.AsyncClient:
    return serve(admin_router(settings, storage, random.Random(1)))


# --- in a browser ---

ALICE = PLAYERS[0]
BOB = Viewer(id="2", login="bob", display_name="Bob")

# Stands in for the game host's admin page (features don't import services).
INDEX = """<!doctype html><div id="app" class="admin-content"></div><script type="module">
import { html, render } from "/static/common/kit.js";
const { PlayerTab } = await import(`/f/cards/player/${location.pathname.slice(1)}.js`);
const player = { id: "1", login: "alice", display_name: "Alice" };
render(html`<${PlayerTab} player=${player} base=${location.pathname} />`, document.getElementById("app"));
</script>"""  # noqa: E501

TOOL = """<!doctype html>
<style>
  :root { --panel: #fff; --panel-2: #eee; --border: #999; --accent: #06c; --radius: 6px; }
  * { box-sizing: border-box; } .row { display: flex; flex-wrap: wrap; gap: 8px; }
</style>
<div id="app" class="admin-content"></div><script type="module">
import { html, render, useRouter } from "/static/common/kit.js";
const base = `/tools/${location.pathname.split("/")[2]}`;
const { AdminPage } = await import(`/f/cards/${base.split("/")[2]}.js`);
const App = () => { useRouter(base); return html`<${AdminPage} base=${base} />`; };
render(html`<${App} />`, document.getElementById("app"));
</script>"""


async def show_nothing(
    *, result: CombatResult, fighters: Sequence[Combatant], replay: ReplaySettings
) -> None:
    """Stands in for the overlay."""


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
    router = admin_router(game, storage, random.Random(1), preview_duel=show_nothing)
    app.include_router(router, prefix="/f/cards/api/admin")
    app.mount("/f/cards/assets", StaticFiles(directory=FEATURE / "assets"))
    app.mount("/f/cards", StaticFiles(directory=FEATURE / "pages"))

    @app.get("/api/admin/players")
    async def players() -> dict[str, list[dict[str, str]]]:  # pyright: ignore[reportUnusedFunction]
        return {"players": [{"id": ALICE.id, "display_name": ALICE.display_name}]}

    @app.get("/tools/{path:path}")
    async def tool(path: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response(TOOL, media_type="text/html")

    @app.get("/{tab}")
    async def index(tab: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        return Response(INDEX, media_type="text/html")

    return app


@pytest.fixture
def url(demo_game: CardsGame, tmp_path: Path) -> Iterator[str]:
    """Alice has a few cards, won a duel against Bob and lost a boss fight with him."""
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
    boss_fight = store.BossFightRecord(
        fought_at="2026-12-02T10:00:00+00:00",
        seed=1,
        boss="survivor",
        outcome="time_up",
        duration=300,
        boss_health=30,
        boss_max_health=120,
        fighters=(
            store.BossFighterRecord(
                player_id=ALICE.id, character="gunslinger", joined_at=12, health=0
            ),
            store.BossFighterRecord(
                player_id=BOB.id, character="gunslinger", joined_at=0, health=40
            ),
        ),
    )

    async def serve() -> None:
        storage = FeatureStorage(tmp_path / "cards.sqlite3", store.MIGRATIONS)
        await storage.run(lambda db: store.receive_cards(db, demo_game, ALICE, cards, equip=True))
        await storage.run(lambda db: store.upsert_player(db, BOB))
        await storage.run(lambda db: store.record_duel(db, duel))
        await storage.run(lambda db: store.record_boss_fight(db, boss_fight))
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
