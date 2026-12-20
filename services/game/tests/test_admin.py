"""The admin area of the player page: who is an admin, the search, and feature admin routes."""

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import APIRouter
from pydantic import BaseModel

from tg_contracts import BroadcasterIdentified, BroadcasterRequested, Viewer
from tg_game.host import GameHost
from tg_game.scenarios import ScenariosSettings, ScenarioTable
from tg_game.web import AdminPolicy, PlayerWeb, SessionStore, TwitchApp, WebSettings, create_app
from tg_game.web.server import rank_players
from tg_runtime import (
    CSRF_HEADER,
    AdminContribution,
    AdminTool,
    ConfigError,
    ConfigStore,
    CurrentAdmin,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    load_features,
)

HEADERS = {CSRF_HEADER: "1"}


class NoSettings(BaseModel):
    pass


STREAMER = Viewer(id="100", login="streamer", display_name="Streamer")


def test_policy_admits_broadcaster_and_listed_logins():
    policy = AdminPolicy(["Mod_Max", "dev-Tester"])
    assert not policy.is_admin(STREAMER), "unknown until a gateway tells"
    policy.broadcaster = STREAMER
    assert policy.is_admin(STREAMER)
    assert policy.is_admin(Viewer(id="7", login="mod_max", display_name="Mod_Max"))
    assert not policy.is_admin(Viewer(id="8", login="someone", display_name="Someone"))


def test_dev_logins_are_admins_only_by_their_dev_id():
    policy = AdminPolicy(["mod_max", "dev-tester"])
    # A dev login can pick any name: the name of a listed Twitch login isn't enough.
    assert not policy.is_admin(Viewer(id="dev-mod_max", login="mod_max", display_name="mod_max"))
    assert policy.is_admin(Viewer(id="dev-Tester", login="tester", display_name="Tester"))


def test_ranking_prefers_exact_then_prefix_and_drops_duplicates():
    a = Viewer(id="1", login="bobby", display_name="Bobby")
    b = Viewer(id="2", login="bob", display_name="Bob")
    c = Viewer(id="3", login="kebob", display_name="Kebob")
    ranked = rank_players([c, a, b, Viewer(id="2", login="bob", display_name="Bob")], "bob")
    assert [v.id for v in ranked] == ["2", "1", "3"]


def admin_router() -> APIRouter:
    router = APIRouter()

    @router.get("/secret")
    async def secret() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"secret": "yes"}  # no CurrentAdmin here: the server must still guard it

    @router.post("/whoami")
    async def whoami(admin: CurrentAdmin) -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"admin": admin.login}

    return router


async def demo_finder(query: str, limit: int) -> list[Viewer]:
    everyone = [
        Viewer(id="1", login="alice", display_name="Alice"),
        Viewer(id="2", login="alicia", display_name="Alicia"),
        Viewer(id="3", login="bob", display_name="Bob"),
    ]
    return [v for v in everyone if query.lower() in v.login][:limit]


async def other_finder(query: str, limit: int) -> list[Viewer]:
    found = [
        Viewer(id="1", login="alice", display_name="Alice"),
        Viewer(id="4", login="al", display_name="Al"),
    ]
    return [v for v in found if query.lower() in v.login][:limit]


@pytest.fixture
async def client(tmp_path: Path) -> AsyncGenerator[httpx2.AsyncClient]:
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    contributions = [
        AdminContribution(
            feature="demo",
            title="Demo",
            router=admin_router(),
            panel="/f/demo/admin.js",
            find_players=demo_finder,
            tools=(AdminTool(key="tune", title="Tuning", module="/f/demo/tune.js"),),
        ),
        AdminContribution(feature="other", title="Other", find_players=other_finder),
    ]
    settings = WebSettings(dev_login=True, admins=["dev-Boss"])
    app = create_app(settings, sessions, None, [], contributions)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost") as client:
        yield client
    await sessions.close()


async def log_in(client: httpx2.AsyncClient, name: str) -> None:
    response = await client.post("/api/login/dev", json={"name": name}, headers=HEADERS)
    assert response.status_code == 200


ADMIN_URLS = [
    "/api/admin/panels",
    "/api/admin/tools",
    "/api/admin/players?q=a",
    "/f/demo/api/admin/secret",
]


@pytest.mark.parametrize("url", ADMIN_URLS)
async def test_admin_routes_need_a_login(client: httpx2.AsyncClient, url: str):
    assert (await client.get(url)).status_code == 401


@pytest.mark.parametrize("url", ADMIN_URLS)
async def test_admin_routes_refuse_other_viewers(client: httpx2.AsyncClient, url: str):
    await log_in(client, "Bob")
    assert (await client.get("/api/session")).json()["admin"] is False
    assert (await client.get(url)).status_code == 403


async def test_admins_reach_panels_search_and_feature_routes(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    assert (await client.get("/api/session")).json()["admin"] is True
    panels = (await client.get("/api/admin/panels")).json()
    assert panels == [{"feature": "demo", "title": "Demo", "panel": "/f/demo/admin.js"}]
    tools = (await client.get("/api/admin/tools")).json()
    assert tools == [
        {"feature": "demo", "key": "tune", "title": "Tuning", "module": "/f/demo/tune.js"}
    ]
    assert (await client.get("/f/demo/api/admin/secret")).json() == {"secret": "yes"}
    response = await client.post("/f/demo/api/admin/whoami", headers=HEADERS)
    assert response.json() == {"admin": "boss"}
    assert "admin.js" in (await client.get("/admin")).text


async def test_search_merges_every_feature(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    found = (await client.get("/api/admin/players", params={"q": "al"})).json()
    assert [p["login"] for p in found] == ["al", "alice", "alicia"]
    found = (await client.get("/api/admin/players", params={"q": "", "limit": 2})).json()
    assert len(found) == 2


async def test_broadcaster_is_admin_and_remembered(tmp_path: Path):
    """End to end through the game host: a gateway announces the broadcaster on request."""
    root = tmp_path / "feature"
    root.mkdir()
    (root / "defaults.toml").write_text("", encoding="utf-8")
    definition = FeatureDefinition(
        key="demo", root=root, settings_model=NoSettings, setup=lambda ctx: None
    )
    (tmp_path / "config").mkdir()
    features = load_features(
        ConfigStore(tmp_path / "config", environ={}), ["demo"], {"demo": definition}
    )
    bus = InMemoryBus()
    requests: list[BroadcasterRequested] = []

    async def answer(event: BroadcasterRequested) -> None:  # stands in for the Twitch gateway
        requests.append(event)
        await bus.publish(BroadcasterIdentified(broadcaster=STREAMER))

    bus.subscribe(BroadcasterRequested, answer)

    async def run_host() -> PlayerWeb:
        web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
        host = GameHost(
            bus, features, ScenarioTable(ScenariosSettings(), []), data_dir=tmp_path, web=web
        )
        task = asyncio.create_task(host.run())
        try:
            # Known in memory only once it is remembered on disk, so stopping right then is safe.
            # The timeout only guards against a hang.
            async with asyncio.timeout(30):
                while web.admins.broadcaster is None:  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        return web

    web = await run_host()
    assert web.admins.is_admin(STREAMER)
    assert len(requests) == 1

    # Remembered for the next start, even if Twitch is off then.
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    assert await sessions.broadcaster() == STREAMER
    await sessions.close()


def make_feature(tmp_path: Path, setup: Any) -> FeatureContext[Any]:
    root = tmp_path / "feature"
    (root / "web").mkdir(parents=True)
    (root / "web" / "index.html").write_text("<p>x</p>", encoding="utf-8")
    (root / "web" / "admin.js").write_text("export function PlayerPanel() {}", encoding="utf-8")
    (root / "web" / "tune.js").write_text("export function AdminPage() {}", encoding="utf-8")
    (root / "defaults.toml").write_text("", encoding="utf-8")
    definition = FeatureDefinition(key="demo", root=root, settings_model=NoSettings, setup=setup)
    (tmp_path / "config").mkdir(exist_ok=True)
    [feature] = load_features(
        ConfigStore(tmp_path / "config", environ={}), ["demo"], {"demo": definition}
    )
    context = FeatureContext(feature, InMemoryBus())
    definition.setup(context)
    return context


def test_admin_panel_is_served_from_the_feature_pages(tmp_path: Path):
    def setup(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.admin(
            title="Demo", panel="admin.js", find_players=demo_finder, tools={"Tuning": "tune.js"}
        )

    contribution = make_feature(tmp_path, setup).admin_contribution
    assert contribution is not None
    assert contribution.panel == "/f/demo/admin.js"
    assert contribution.tools == (AdminTool(key="tune", title="Tuning", module="/f/demo/tune.js"),)


def test_admin_panel_needs_pages_and_the_file(tmp_path: Path):
    def without_pages(ctx: FeatureContext[Any]) -> None:
        ctx.admin(title="Demo", panel="admin.js")

    def missing_file(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.admin(title="Demo", panel="nope.js")

    with pytest.raises(RuntimeError, match=r"need ctx\.web"):
        make_feature(tmp_path / "a", without_pages)
    with pytest.raises(ConfigError, match="no admin module"):
        make_feature(tmp_path / "b", missing_file)
