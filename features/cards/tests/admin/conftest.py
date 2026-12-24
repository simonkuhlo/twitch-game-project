"""The admin API, behind a stand-in for the web server that logs in an admin."""

import random
from collections.abc import AsyncGenerator, Awaitable, Callable
from pathlib import Path

import httpx2
import pytest
from fastapi import APIRouter, FastAPI, Request, Response

from tg_contracts import Viewer
from tg_feature_cards import CardsGame, store
from tg_feature_cards.admin import admin_router
from tg_runtime import Admin, FeatureStorage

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
