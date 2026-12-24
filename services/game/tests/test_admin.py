"""The admin area of the player page: who is an admin, the search, and feature admin routes."""

import asyncio
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from fastapi import APIRouter
from pydantic import BaseModel

from tg_contracts import (
    BroadcasterIdentified,
    BroadcasterRequested,
    FeatureSetupReported,
    Viewer,
)
from tg_game.host import GameHost
from tg_game.scenarios import ScenariosSettings, ScenarioTable
from tg_game.web import AdminPolicy, PlayerWeb, SessionStore, TwitchApp, WebSettings, create_app
from tg_game.web.players import PlayerListEntry, merge_players, rank_players, sort_players
from tg_runtime import (
    CSRF_HEADER,
    AdminContribution,
    AdminModule,
    ConfigError,
    ConfigStore,
    CurrentAdmin,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    PlayerRow,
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


def entry(id: str, name: str, **values: int) -> PlayerListEntry:
    return PlayerListEntry(id=id, login=name.lower(), display_name=name, values={**values})


def test_ranking_prefers_exact_then_prefix():
    ranked = rank_players([entry("3", "Kebob"), entry("1", "Bobby"), entry("2", "Bob")], "bob")
    assert [p.id for p in ranked] == ["2", "1", "3"]


def test_merging_keeps_the_values_of_every_feature():
    alice = Viewer(id="1", login="alice", display_name="Alice")
    renamed = Viewer(id="1", login="alice2", display_name="Alice2")
    merged = merge_players(
        {
            "a": [PlayerRow(alice, {"n": 1})],
            "b": [PlayerRow(renamed, {"n": 2}), PlayerRow(STREAMER)],
        }
    )
    assert [p.login for p in merged] == ["alice", "streamer"]
    assert merged[0].values == {"a/n": 1, "b/n": 2}


def test_sorting_puts_missing_values_last_in_both_directions():
    players = [entry("1", "bob", n=2), entry("2", "Al"), entry("3", "Cy", n=10)]
    ids = {
        (key, desc): [p.id for p in sort_players(players, key, descending=desc)]
        for key in ("n", "name")
        for desc in (False, True)
    }
    assert ids["n", False] == ["1", "3", "2"]
    assert ids["n", True] == ["3", "1", "2"]
    assert ids["name", False] == ["2", "1", "3"], "any case"
    assert ids["name", True] == ["3", "1", "2"]


def admin_router() -> APIRouter:
    router = APIRouter()

    @router.get("/secret")
    async def secret() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"secret": "yes"}  # no CurrentAdmin here: the server must still guard it

    @router.post("/whoami")
    async def whoami(admin: CurrentAdmin) -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"admin": admin.login}

    return router


async def demo_finder(query: str) -> list[PlayerRow]:
    everyone = [
        PlayerRow(Viewer(id="1", login="alice", display_name="Alice"), {"wins": 2}),
        PlayerRow(Viewer(id="2", login="alicia", display_name="Alicia"), {"wins": 11}),
        PlayerRow(Viewer(id="3", login="bob", display_name="Bob"), {"wins": 5}),
    ]
    return [row for row in everyone if query.lower() in row.player.login]


async def other_finder(query: str) -> list[PlayerRow]:
    found = [
        PlayerRow(Viewer(id="1", login="alice", display_name="Alice")),
        PlayerRow(Viewer(id="4", login="al", display_name="Al")),
    ]
    return [row for row in found if query.lower() in row.player.login]


@pytest.fixture
async def client(tmp_path: Path) -> AsyncGenerator[httpx2.AsyncClient]:
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    contributions = [
        AdminContribution(
            feature="demo",
            title="Demo",
            router=admin_router(),
            tabs=(AdminModule(key="wins", title="Wins", module="/f/demo/wins.js"),),
            find_players=demo_finder,
            columns={"wins": "Won"},
            tools=(AdminModule(key="tune", title="Tuning", module="/f/demo/tune.js"),),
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
    "/api/admin/menu",
    "/api/admin/players?q=a",
    "/api/admin/players/1",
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


async def test_admins_reach_the_menu_and_feature_routes(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    assert (await client.get("/api/session")).json()["admin"] is True
    demo = {"feature": "demo", "feature_title": "Demo"}
    assert (await client.get("/api/admin/menu")).json() == {
        "pages": [],
        "tools": [{**demo, "key": "tune", "title": "Tuning", "module": "/f/demo/tune.js"}],
        "tabs": [{**demo, "key": "wins", "title": "Wins", "module": "/f/demo/wins.js"}],
        "setups": [],
    }
    assert (await client.get("/f/demo/api/admin/secret")).json() == {"secret": "yes"}
    response = await client.post("/f/demo/api/admin/whoami", headers=HEADERS)
    assert response.json() == {"admin": "boss"}
    for page in ("/admin", "/admin/players/1/demo/wins"):
        assert "admin.js" in (await client.get(page)).text


async def test_search_merges_every_feature(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    found = (await client.get("/api/admin/players", params={"q": "al"})).json()
    assert found["columns"] == [{"key": "demo/wins", "title": "Won"}]
    assert [p["login"] for p in found["players"]] == ["al", "alice", "alicia"]
    assert [p["values"] for p in found["players"]] == [{}, {"demo/wins": 2}, {"demo/wins": 11}]


async def test_sorting_covers_all_players_not_only_the_ones_shown(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    query = {"sort": "-demo/wins", "limit": 1}
    found = (await client.get("/api/admin/players", params=query)).json()
    assert [p["login"] for p in found["players"]] == ["alicia"]
    assert found["total"] == 4
    assert (await client.get("/api/admin/players", params={"sort": "nope"})).status_code == 422


async def test_one_player_by_id(client: httpx2.AsyncClient):
    await log_in(client, "Boss")
    player = (await client.get("/api/admin/players/4")).json()
    assert player == {"id": "4", "login": "al", "display_name": "Al"}
    assert (await client.get("/api/admin/players/5")).status_code == 404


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
    (root / "web" / "admin.js").write_text("export function PlayerTab() {}", encoding="utf-8")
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


def test_admin_modules_are_served_from_the_feature_pages(tmp_path: Path):
    def setup(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.admin(
            title="Demo",
            tabs={"Wins": "admin.js"},
            find_players=demo_finder,
            columns={"wins": "Won"},
            tools={"Tuning": "tune.js"},
        )

    contribution = make_feature(tmp_path, setup).admin_contribution
    assert contribution is not None
    assert contribution.tabs == (AdminModule(key="admin", title="Wins", module="/f/demo/admin.js"),)
    assert contribution.tools == (
        AdminModule(key="tune", title="Tuning", module="/f/demo/tune.js"),
    )
    assert contribution.columns == {"wins": "Won"}


def test_admin_contributions_that_cannot_work_are_refused(tmp_path: Path):
    def without_pages(ctx: FeatureContext[Any]) -> None:
        ctx.admin(title="Demo", tabs={"Wins": "admin.js"})

    def missing_file(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.admin(title="Demo", tabs={"Wins": "nope.js"})

    def same_address(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.admin(title="Demo", pages={"A": "tune.js"}, tools={"B": "tune.js"})

    def columns_without_values(ctx: FeatureContext[Any]) -> None:
        ctx.admin(title="Demo", columns={"wins": "Won"})

    with pytest.raises(RuntimeError, match=r"need ctx\.web"):
        make_feature(tmp_path / "a", without_pages)
    with pytest.raises(ConfigError, match="no admin module"):
        make_feature(tmp_path / "b", missing_file)
    with pytest.raises(RuntimeError, match="same name"):
        make_feature(tmp_path / "c", same_address)
    with pytest.raises(RuntimeError, match="need find_players"):
        make_feature(tmp_path / "d", columns_without_values)


async def test_a_guided_setup_is_reported_when_the_page_is_there(tmp_path: Path):
    contexts: list[FeatureContext[Any]] = []

    def setup(ctx: FeatureContext[Any]) -> None:
        contexts.append(ctx)
        ctx.web(title="Demo", pages="web")
        ctx.guided_setup(title="Set up the demo", module="tune.js", ready=False)

    context = make_feature(tmp_path, setup)
    bus = InMemoryBus()
    reports: list[FeatureSetupReported] = []

    async def collect(event: FeatureSetupReported) -> None:
        if not reports:
            async with httpx2.AsyncClient() as http:
                assert (await http.get(f"{web.local_url}{event.page[1:]}")).status_code == 200
        reports.append(event)

    bus.subscribe(FeatureSetupReported, collect)
    web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
    table = ScenarioTable(ScenariosSettings(), [])
    host = GameHost(bus, [context.feature], table, data_dir=tmp_path, web=web)
    task = asyncio.create_task(host.run())
    async with asyncio.timeout(30):
        while not reports:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    await contexts[-1].report_setup(ready=True)
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert [(r.feature, r.title, r.page, r.ready) for r in reports] == [
        ("demo", "Set up the demo", "/admin/setup/demo", False),
        ("demo", "Set up the demo", "/admin/setup/demo", True),
    ]


async def test_guided_setups_that_cannot_work_are_refused(tmp_path: Path):
    def without_pages(ctx: FeatureContext[Any]) -> None:
        ctx.guided_setup(title="Demo", module="tune.js", ready=False)

    def twice(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", pages="web")
        ctx.guided_setup(title="Demo", module="tune.js", ready=False)
        ctx.guided_setup(title="Demo", module="tune.js", ready=False)

    with pytest.raises(RuntimeError, match=r"need ctx\.web"):
        make_feature(tmp_path / "a", without_pages)
    with pytest.raises(RuntimeError, match="twice"):
        make_feature(tmp_path / "b", twice)

    def nothing(ctx: FeatureContext[Any]) -> None:
        pass

    with pytest.raises(RuntimeError, match="no guided setup"):
        await make_feature(tmp_path / "c", nothing).report_setup(ready=True)
