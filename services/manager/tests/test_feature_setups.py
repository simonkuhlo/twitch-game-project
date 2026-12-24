"""Guided setups of features in the manager, with a demo feature the manager knows nothing of."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic import BaseModel

from tg_contracts import Message, RestartSystem
from tg_manager.manager import Manager, ManagerSettings
from tg_manager.web import WebServer
from tg_runtime import FeatureContext, FeatureDefinition

TIMEOUT_S = 20


class DemoSettings(BaseModel):
    ready: bool = False


def demo_feature(root: Path, *, key: str = "demo", guided: bool = True) -> FeatureDefinition[Any]:
    pages = root / "pages"
    pages.mkdir(parents=True)
    (root / "defaults.toml").write_text("", encoding="utf-8")
    (pages / "index.html").write_text("<p>demo</p>", encoding="utf-8")
    (pages / "setup.js").write_text("export const SetupPage = () => null;", encoding="utf-8")

    def setup(ctx: FeatureContext[DemoSettings]) -> None:
        ctx.web(title="Demo", pages="pages")
        if guided:
            ctx.guided_setup(title="Set up the demo", module="setup.js", ready=ctx.settings.ready)

    return FeatureDefinition(key=key, root=root, settings_model=DemoSettings, setup=setup)


@pytest.fixture
def config(tmp_path: Path) -> Path:
    config = tmp_path / "config"
    (config / "features").mkdir(parents=True)
    (config / "app.toml").write_text(
        f'[features]\nenabled = ["demo", "plain"]\n'
        f'[storage]\ndata_dir = "{(tmp_path / "data").as_posix()}"\n',
        encoding="utf-8",
    )
    for name in ("overlay", "web"):
        (config / f"{name}.toml").write_text("port = 0\n", encoding="utf-8")
    for name in ("obs", "twitch"):
        (config / f"{name}.toml").write_text("enabled = false\n", encoding="utf-8")
    return config


@pytest.fixture
async def manager(config: Path, tmp_path: Path) -> AsyncGenerator[Manager]:
    available = {
        "demo": demo_feature(tmp_path / "demo"),
        "plain": demo_feature(tmp_path / "plain", key="plain", guided=False),
    }
    manager = Manager(config, ManagerSettings(port=0), environ={}, available=available)
    yield manager
    await manager.stop_system("test")


@pytest.fixture
async def client(manager: Manager) -> AsyncGenerator[httpx2.AsyncClient]:
    web = WebServer(manager)
    async with web.running():
        base = f"http://127.0.0.1:{web.bound_port}"
        headers = {"X-Tgame": "1"}
        async with httpx2.AsyncClient(base_url=base, headers=headers, timeout=TIMEOUT_S) as client:
            yield client


async def until(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(TIMEOUT_S):
        while not condition():  # noqa: ASYNC110 - polling is simplest in tests
            await asyncio.sleep(0.02)


def setups(manager: Manager) -> dict[str, bool]:
    return {s.feature: s.ready for s in manager.snapshot().feature_setups}


async def test_only_features_with_a_setup_are_listed_with_their_state(
    manager: Manager, config: Path
):
    await manager.start_system()
    await until(lambda: setups(manager))
    [setup] = manager.snapshot().feature_setups
    assert (setup.feature, setup.title, setup.ready) == ("demo", "Set up the demo", False)

    (config / "features" / "demo.toml").write_text("[settings]\nready = true\n", encoding="utf-8")
    await manager.restart_system("test")
    await until(lambda: setups(manager) == {"demo": True})

    await manager.stop_service("game")
    assert setups(manager) == {}, "nothing to open"


async def test_one_click_opens_the_setup_signed_in(manager: Manager, client: httpx2.AsyncClient):
    refused = await client.post("/api/admin-link", json={"feature": "demo"})
    assert refused.status_code == 409

    await manager.start_system()
    await until(lambda: setups(manager))
    for feature, page in (("demo", "/admin/setup/demo"), (None, "/admin")):
        url = (await client.post("/api/admin-link", json={"feature": feature})).json()["url"]
        async with httpx2.AsyncClient(timeout=TIMEOUT_S) as browser:
            opened = await browser.get(url)
            assert opened.headers["location"] == page
            session = await browser.get(httpx2.URL(url).join("/api/session"))
            assert session.json()["admin"] is True
    assert (await client.post("/api/admin-link", json={"feature": "plain"})).status_code == 409
    token = url.rpartition("/")[2]
    assert token not in str(manager.history), "the live events are no place for it"


async def test_without_the_player_page_the_setup_says_so(
    manager: Manager, client: httpx2.AsyncClient, config: Path
):
    (config / "web.toml").write_text("enabled = false\n", encoding="utf-8")
    await manager.start_system()
    await until(lambda: setups(manager) == {"demo": False})
    answer = await client.post("/api/admin-link", json={"feature": "demo"})
    assert answer.status_code == 409
    assert "switched off" in answer.json()["detail"]


async def test_the_admin_area_restarts_the_system(manager: Manager, client: httpx2.AsyncClient):
    requests: list[Message] = []

    async def record(message: Message) -> None:
        if isinstance(message, RestartSystem):
            requests.append(message)

    manager.observe(Message, record)
    await manager.start_system()
    await until(lambda: setups(manager))
    before = manager.system
    url = (await client.post("/api/admin-link", json={})).json()["url"]
    async with httpx2.AsyncClient(timeout=TIMEOUT_S, headers={"X-Tgame": "1"}) as browser:
        await browser.get(url)
        answer = await browser.post(httpx2.URL(url).join("/api/admin/restart"))
        assert answer.status_code == 202
        await until(lambda: manager.system is not before and setups(manager))
        assert len(requests) == 1

        # The session is still good, so a setup can go on where it was.
        assert manager.system is not None
        assert manager.system.game.web is not None
        session = await browser.get(f"{manager.system.game.web.local_url}api/session")
        assert session.json()["admin"] is True
