"""The manager's one-time links to the admin area, and the streamer's session without a login."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx2
import pytest
from fastapi import APIRouter

from tg_contracts import Viewer
from tg_game.web import PlayerWeb, SessionStore, TwitchApp, WebSettings, create_app
from tg_game.web.operator import OperatorLinks
from tg_runtime import (
    CSRF_HEADER,
    OPERATOR,
    AdminContribution,
    CurrentAdmin,
    CurrentViewer,
    WebContribution,
)

OPERATOR_COOKIE = WebSettings().operator_cookie
PAGE = "/admin/setup/demo"
PUBLIC = "https://game.example.com"
HEADERS = {CSRF_HEADER: "1"}


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class Site:
    """The player page with links, and browsers that open it from different places."""

    def __init__(self, sessions: SessionStore, settings: WebSettings) -> None:
        self.sessions = sessions
        self.clock = Clock()
        self.links = OperatorLinks(seconds=60, clock=self.clock)
        self.logins: list[Viewer] = []
        self.restarts: list[str] = []
        admin, player = APIRouter(), APIRouter()

        @admin.get("/whoami")
        async def whoami(admin: CurrentAdmin) -> dict[str, str | None]:  # pyright: ignore[reportUnusedFunction]
            return {"login": admin.login, "viewer": admin.viewer and admin.viewer.id}

        @player.get("/me")
        async def me(viewer: CurrentViewer) -> str:  # pyright: ignore[reportUnusedFunction]
            return viewer.id

        async def on_login(viewer: Viewer, _: bool) -> None:
            self.logins.append(viewer)

        async def on_restart(requested_by: str) -> None:
            self.restarts.append(requested_by)

        self.app = create_app(
            settings,
            sessions,
            None,
            [WebContribution(feature="demo", title="Demo", router=player)],
            [AdminContribution(feature="demo", title="Demo", router=admin)],
            links=self.links,
            on_login=on_login,
            on_restart=on_restart,
        )

    @asynccontextmanager
    async def browser(
        self,
        ip: str = "127.0.0.1",
        base: str = "http://localhost:8092",
        headers: dict[str, str] | None = None,
    ) -> AsyncGenerator[httpx2.AsyncClient]:
        transport = httpx2.ASGITransport(app=self.app, client=(ip, 1234))
        async with httpx2.AsyncClient(
            transport=transport, base_url=base, headers={**HEADERS, **(headers or {})}
        ) as client:
            yield client

    def link(self, page: str = PAGE) -> str:
        return f"/login/operator/{self.links.create(page)}"


# Everything that could let somebody in from elsewhere is on: the links must not care.
OPEN = WebSettings(
    host="0.0.0.0", public_url=PUBLIC, login="redirect", admin_from_internet=True, admins=["mod"]
)


@pytest.fixture
async def site(tmp_path: Path) -> AsyncGenerator[Site]:
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    yield Site(sessions, OPEN)
    await sessions.close()


async def is_admin(browser: httpx2.AsyncClient) -> bool:
    return (await browser.get("/f/demo/api/admin/whoami")).status_code == 200


@pytest.mark.parametrize("ip", ["127.0.0.1", "::1", "::ffff:127.0.0.1"])
async def test_a_link_opens_its_page_signed_in(site: Site, ip: str):
    async with site.browser(ip) as browser:
        assert not await is_admin(browser)
        response = await browser.get(site.link())
        assert (response.status_code, response.headers["location"]) == (303, PAGE)
        cookie = response.headers["set-cookie"].lower()
        assert "httponly" in cookie
        assert "samesite=strict" in cookie
        who = (await browser.get("/f/demo/api/admin/whoami")).json()
        assert who == {"login": OPERATOR, "viewer": None}


async def test_the_streamer_without_a_login_is_not_a_player(site: Site):
    async with site.browser() as browser:
        await browser.get(site.link())
        session = (await browser.get("/api/session")).json()
        assert (session["viewer"], session["admin"], session["operator"]) == (None, True, True)
        assert (await browser.get("/f/demo/api/me")).status_code == 401
    assert site.logins == []


async def test_a_players_login_stays_as_it_is(site: Site):
    async with site.browser() as browser:
        viewer = Viewer(id="7", login="someone", display_name="Someone")
        browser.cookies.set("tgame_session", await site.sessions.create(viewer))
        assert not await is_admin(browser)
        await browser.get(site.link())
        assert (await browser.get("/f/demo/api/me")).json() == "7"
        who = (await browser.get("/f/demo/api/admin/whoami")).json()
        assert who == {"login": OPERATOR, "viewer": None}, "not in the player's name"


async def test_a_link_works_only_once(site: Site):
    link = site.link()
    async with site.browser() as first, site.browser() as second:
        await first.get(link)
        response = await second.get(link)
        assert response.headers["location"] == "/admin?login=link"
        assert "set-cookie" not in response.headers
        assert not await is_admin(second)


async def test_a_link_expires(site: Site):
    link = site.link()
    site.clock.now = 60
    async with site.browser() as browser:
        assert (await browser.get(link)).headers["location"] == "/admin?login=link"
        assert not await is_admin(browser)


ELSEWHERE = [
    pytest.param({"ip": "192.168.1.20"}, id="another computer"),
    pytest.param({"base": PUBLIC}, id="public address"),
    pytest.param({"headers": {"X-Forwarded-For": "203.0.113.9"}}, id="tunnel"),
]


@pytest.mark.parametrize("place", ELSEWHERE)
async def test_a_link_is_refused_from_elsewhere_and_used_up(site: Site, place: dict[str, str]):
    link = site.link()
    async with site.browser(**place) as other, site.browser() as here:  # pyright: ignore[reportArgumentType]
        response = await other.get(link)
        assert response.status_code == 403
        assert "set-cookie" not in response.headers
        assert (await here.get(link)).headers["location"] == "/admin?login=link"


@pytest.mark.parametrize("place", ELSEWHERE)
async def test_a_stolen_session_is_worth_nothing_elsewhere(site: Site, place: dict[str, str]):
    token = await site.sessions.create_operator(seconds=3600)
    async with site.browser(**place) as other, site.browser() as here:  # pyright: ignore[reportArgumentType]
        other.headers["Cookie"] = here.headers["Cookie"] = f"{OPERATOR_COOKIE}={token}"
        assert await is_admin(here)
        assert not await is_admin(other)


async def test_sessions_end(site: Site):
    async with site.browser() as browser:
        browser.headers["Cookie"] = (
            f"{OPERATOR_COOKIE}={await site.sessions.create_operator(seconds=-1)}"
        )
        assert not await is_admin(browser)
    async with site.browser() as browser:
        await browser.get(site.link())
        token = browser.cookies[OPERATOR_COOKIE]
        await browser.post("/api/logout")
        assert not await is_admin(browser)
        assert not await site.sessions.is_operator(token), "gone on the server too"


async def test_restarting_is_for_admins(site: Site):
    async with site.browser() as browser:
        assert (await browser.post("/api/admin/restart")).status_code == 401
        await browser.get(site.link())
        assert (await browser.post("/api/admin/restart")).status_code == 202
    assert site.restarts == [OPERATOR]


async def test_links_of_the_running_page(tmp_path: Path):
    web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
    for page in ("/", "/f/demo/", "//evil.test", "/admin/../f", "/administrator", "/admin?x=1"):
        with pytest.raises(ValueError, match="not a page of the admin area"):
            web.operator_link(page)
    async with web.serving([]), httpx2.AsyncClient(timeout=20) as browser:
        async with asyncio.timeout(20):
            response = await browser.get(web.operator_link())
        assert urlsplit(response.headers["location"]).path == "/admin"
        assert (await browser.get(f"{web.local_url}api/session")).json()["operator"] is True
