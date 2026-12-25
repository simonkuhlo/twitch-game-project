"""The player web page: logins, sessions, protections and feature contributions."""

import asyncio
import base64
import hashlib
import logging
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx2
import pytest
from fastapi import APIRouter
from pydantic import BaseModel, ValidationError

from tg_contracts import Viewer
from tg_game.host import GameHost
from tg_game.scenarios import ScenariosSettings, ScenarioTable
from tg_game.web import PlayerWeb, SessionStore, TwitchApp, TwitchLogin, WebSettings, create_app
from tg_runtime import (
    CSRF_HEADER,
    ConfigStore,
    CurrentViewer,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    WebContribution,
    load_features,
)

SESSION_COOKIE = WebSettings().session_cookie
LOGIN_COOKIE = WebSettings().login_cookie
HEADERS = {CSRF_HEADER: "1"}
APP = TwitchApp("cid", auth_url="https://id.test/oauth2", api_url="https://api.test/helix")


class NoSettings(BaseModel):
    pass


class FakeTwitch:
    """Twitch's OAuth endpoints, as far as the player page uses them."""

    def __init__(self) -> None:
        self.polls_until_confirmed = 1
        self.token_client_id = "cid"
        self.revoked: list[str] = []
        self.device_scopes: list[str] = []
        self.failures: dict[str, int | None] = {}
        """Path → HTTP status it answers with (``None``: the network is down)."""
        self.challenge = ""
        self.redirect_uri = ""
        """What the last redirect login was started with; the code only works with them."""

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        form = {
            k: v[0] for k, v in parse_qs(request.content.decode(), keep_blank_values=True).items()
        }
        if request.url.path in self.failures:
            status = self.failures[request.url.path]
            if status is None:
                raise httpx2.ConnectError("network is down", request=request)
            return httpx2.Response(status, text="Service Unavailable")
        match request.url.path:
            case "/oauth2/device":
                self.device_scopes.append(form["scopes"])
                return httpx2.Response(
                    200,
                    json={
                        "device_code": "dev-code",
                        "user_code": "ABCD-EFGH",
                        "verification_uri": "https://www.twitch.tv/activate?device-code=ABCDEFGH",
                        "expires_in": 1800,
                        "interval": 0,
                    },
                )
            case "/oauth2/token" if form["grant_type"] == "authorization_code":
                digest = hashlib.sha256(form["code_verifier"].encode()).digest()
                proof = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
                expected = ("the-code", self.redirect_uri, self.challenge)
                if (form["code"], form["redirect_uri"], proof) != expected:
                    return httpx2.Response(400, json={"status": 400, "message": "Invalid code"})
                assert "client_secret" not in form
                return httpx2.Response(200, json={"access_token": "code-token"})
            case "/oauth2/token":
                if form["device_code"] != "dev-code":
                    return httpx2.Response(
                        400, json={"status": 400, "message": "invalid device code"}
                    )
                if self.polls_until_confirmed > 0:
                    self.polls_until_confirmed -= 1
                    return httpx2.Response(
                        400, json={"status": 400, "message": "authorization_pending"}
                    )
                return httpx2.Response(200, json={"access_token": "viewer-token"})
            case "/oauth2/validate":
                token = request.headers["Authorization"].removeprefix("OAuth ")
                if token not in ("viewer-token", "code-token"):
                    return httpx2.Response(401, json={"status": 401, "message": "invalid"})
                return httpx2.Response(
                    200,
                    json={"client_id": self.token_client_id, "login": "alice", "user_id": "42"},
                )
            case "/oauth2/revoke":
                self.revoked.append(form["token"])
                return httpx2.Response(200)
            case "/helix/users":
                return httpx2.Response(200, json={"data": [{"id": "42", "display_name": "Alice"}]})
            case path:
                return httpx2.Response(404, json={"message": f"unexpected {path}"})


def hello_router() -> APIRouter:
    router = APIRouter()

    @router.get("/hello")
    async def hello(viewer: CurrentViewer) -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"hello": viewer.display_name}

    return router


@pytest.fixture
def twitch() -> FakeTwitch:
    return FakeTwitch()


@pytest.fixture
def pages(tmp_path: Path) -> Path:
    folder = tmp_path / "demo-web"
    folder.mkdir()
    (folder / "index.html").write_text("<p>demo page</p>", encoding="utf-8")
    return folder


async def client_for(
    tmp_path: Path,
    twitch: FakeTwitch | None,
    pages: Path | None = None,
    **settings: Any,
) -> AsyncGenerator[httpx2.AsyncClient]:
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    async with httpx2.AsyncClient(transport=twitch.transport if twitch else None) as http:
        login = TwitchLogin(APP, http) if twitch else None
        contribution = WebContribution(
            feature="demo", title="Demo", router=hello_router(), pages_dir=pages
        )
        app = create_app(WebSettings(**settings), sessions, login, [contribution])
        transport = httpx2.ASGITransport(app=app)
        base = "http://localhost:8092"
        async with httpx2.AsyncClient(transport=transport, base_url=base) as client:
            yield client
    await sessions.close()


@pytest.fixture
async def client(
    tmp_path: Path, twitch: FakeTwitch, pages: Path
) -> AsyncGenerator[httpx2.AsyncClient]:
    async for c in client_for(tmp_path, twitch, pages, dev_login=True):
        yield c


async def test_feature_routes_need_a_login(client: httpx2.AsyncClient):
    assert (await client.get("/f/demo/api/hello")).status_code == 401

    response = await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
    assert response.json() == {"id": "dev-Bob", "login": "bob", "display_name": "Bob"}
    assert (await client.get("/f/demo/api/hello")).json() == {"hello": "Bob"}
    assert "demo page" in (await client.get("/f/demo/")).text


async def test_session_lists_pages_and_login_method(client: httpx2.AsyncClient):
    session = (await client.get("/api/session")).json()
    assert session == {
        "viewer": None,
        "login": "device_code",
        "twitch_ready": True,
        "dev_login": True,
        "dev_admins": [],
        "pages": [{"feature": "demo", "title": "Demo", "url": "/f/demo/"}],
        "admin": False,
        "operator": False,
    }


async def test_changes_need_the_header(client: httpx2.AsyncClient):
    response = await client.post("/api/login/dev", json={"name": "Bob"})
    assert response.status_code == 403
    assert SESSION_COOKIE not in client.cookies


async def test_foreign_host_names_are_rejected(client: httpx2.AsyncClient):
    # DNS rebinding: an attacker's domain resolving to 127.0.0.1.
    response = await client.get("/api/session", headers={"Host": "evil.example"})
    assert response.status_code == 400


async def test_dev_login_is_off_by_default(tmp_path: Path, twitch: FakeTwitch):
    async for client in client_for(tmp_path, twitch):
        response = await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
        assert response.status_code == 404
        assert (await client.get("/api/session")).json()["dev_login"] is False


async def test_admins_with_a_dev_login_are_offered(tmp_path: Path):
    admins = ["dev-Boss", "a_mod"]
    async for client in client_for(tmp_path, None, dev_login=True, admins=admins):
        assert (await client.get("/api/session")).json()["dev_admins"] == ["Boss"]
    async for client in client_for(tmp_path, None, admins=admins):
        assert (await client.get("/api/session")).json()["dev_admins"] == [], "dev login is off"


async def test_games_with_their_own_cookies_keep_their_logins_apart(tmp_path: Path):
    """Browsers send the cookies of localhost to every port."""
    async for client in client_for(tmp_path, None, dev_login=True, cookie_prefix="other"):
        client.cookies.set(SESSION_COOKIE, "of the first game")
        await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
        assert (await client.get("/api/session")).json()["viewer"]["login"] == "bob"
        await client.post("/api/logout", headers=HEADERS)
        assert dict(client.cookies) == {SESSION_COOKIE: "of the first game"}


async def test_logout_ends_the_session(client: httpx2.AsyncClient):
    await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
    await client.post("/api/logout", headers=HEADERS)
    assert (await client.get("/api/session")).json()["viewer"] is None
    assert (await client.get("/f/demo/api/hello")).status_code == 401


async def test_sessions_survive_a_restart(tmp_path: Path):
    viewer = Viewer(id="42", login="alice", display_name="Alice")
    first = SessionStore(tmp_path / "web.sqlite3", days=1)
    token = await first.create(viewer)
    await first.close()

    second = SessionStore(tmp_path / "web.sqlite3", days=1)
    try:
        assert await second.viewer(token) == viewer
        assert await second.viewer("guessed") is None
    finally:
        await second.close()


async def test_device_login(client: httpx2.AsyncClient, twitch: FakeTwitch):
    started = (await client.post("/api/login/device", headers=HEADERS)).json()
    assert started["user_code"] == "ABCD-EFGH"
    assert twitch.device_scopes == [""], "identity only: no scopes"

    first = await client.post(f"/api/login/device/{started['id']}", headers=HEADERS)
    assert first.json()["status"] == "pending"
    second = await client.post(f"/api/login/device/{started['id']}", headers=HEADERS)
    assert second.json()["status"] == "done"

    assert (await client.get("/f/demo/api/hello")).json() == {"hello": "Alice"}
    assert twitch.revoked == ["viewer-token"], "the token is thrown away right after"
    gone = await client.post(f"/api/login/device/{started['id']}", headers=HEADERS)
    assert gone.json()["status"] == "failed"


@pytest.mark.parametrize("failure", [503, 429, None])
async def test_device_login_can_be_retried_when_twitch_fails(
    client: httpx2.AsyncClient, twitch: FakeTwitch, failure: int | None
):
    twitch.failures["/oauth2/device"] = failure
    response = await client.post("/api/login/device", headers=HEADERS)
    assert response.status_code == 502
    assert "Try again" in response.json()["detail"]

    twitch.failures.clear()
    assert (await client.post("/api/login/device", headers=HEADERS)).status_code == 200


@pytest.mark.parametrize("failure", [503, 429, None])
@pytest.mark.parametrize("path", ["/oauth2/token", "/oauth2/validate"])
async def test_device_login_survives_a_failing_poll(
    client: httpx2.AsyncClient, twitch: FakeTwitch, path: str, failure: int | None
):
    twitch.polls_until_confirmed = 0
    started = (await client.post("/api/login/device", headers=HEADERS)).json()
    url = f"/api/login/device/{started['id']}"

    twitch.failures[path] = failure
    status = (await client.post(url, headers=HEADERS)).json()
    assert status["status"] == "pending"
    assert "isn't answering" in status["message"]
    assert twitch.revoked == []

    if path == "/oauth2/validate":
        twitch.failures = {"/oauth2/token": 400}  # Twitch gives out the token only once
    else:
        twitch.failures.clear()
    assert (await client.post(url, headers=HEADERS)).json()["status"] == "done"
    assert twitch.revoked == ["viewer-token"]


async def test_login_works_without_the_display_name(client: httpx2.AsyncClient, twitch: FakeTwitch):
    twitch.polls_until_confirmed = 0
    twitch.failures["/helix/users"] = None
    started = (await client.post("/api/login/device", headers=HEADERS)).json()
    status = (await client.post(f"/api/login/device/{started['id']}", headers=HEADERS)).json()
    assert status["viewer"]["display_name"] == "alice"


PUBLIC = "https://game.example"


async def start_redirect(
    client: httpx2.AsyncClient, twitch: FakeTwitch, url: str = "/login/twitch"
) -> dict[str, str]:
    """Click "Log in with Twitch"; returns the query Twitch sends the browser back with."""
    response = await client.get(url)
    assert response.status_code == 307
    target = urlsplit(response.headers["location"])
    assert target.netloc == "id.test"
    query = {k: v[0] for k, v in parse_qs(target.query, keep_blank_values=True).items()}
    assert (query["response_type"], query["scope"]) == ("code", "")
    assert query["code_challenge_method"] == "S256"
    twitch.challenge, twitch.redirect_uri = query["code_challenge"], query["redirect_uri"]
    return {"code": "the-code", "state": query["state"]}


@pytest.mark.parametrize("base", ["http://localhost:8092", PUBLIC])
async def test_redirect_login(tmp_path: Path, twitch: FakeTwitch, pages: Path, base: str):
    async for client in client_for(tmp_path, twitch, pages, login="redirect", public_url=PUBLIC):
        client.base_url = base
        answer = await start_redirect(client, twitch, "/login/twitch?next=/f/demo/")
        assert twitch.redirect_uri == f"{base}/login/callback", "back to where it started"

        response = await client.get("/login/callback", params=answer)
        assert (response.status_code, response.headers["location"]) == (303, "/f/demo/")
        assert (await client.get("/f/demo/api/hello")).json() == {"hello": "Alice"}
        assert twitch.revoked == ["code-token"]
        assert LOGIN_COOKIE not in client.cookies
        cookies = response.headers.get_list("set-cookie")
        session = next(c for c in cookies if c.startswith(SESSION_COOKIE))
        assert ("Secure" in session) is (base == PUBLIC)


async def test_a_login_returns_to_the_admin_page_it_started_from(
    tmp_path: Path, twitch: FakeTwitch
):
    page = "/admin/players/dev-A%20b.c/cards/duels"
    async for client in client_for(tmp_path, twitch, login="redirect"):
        answer = await start_redirect(client, twitch, f"/login/twitch?{urlencode({'next': page})}")
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == page


async def test_a_login_returns_to_the_feature_page_it_started_from(
    tmp_path: Path, twitch: FakeTwitch, pages: Path
):
    page = "/f/demo/loadout/hunt%2Fgunslinger"
    async for client in client_for(tmp_path, twitch, pages, login="redirect"):
        answer = await start_redirect(client, twitch, f"/login/twitch?{urlencode({'next': page})}")
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == page


async def test_feature_pages_have_addresses_below_their_own(client: httpx2.AsyncClient):
    script = await client.get("/f/demo/missing.js", headers={"accept": "*/*"})
    assert script.status_code == 404
    client.headers["accept"] = "text/html,*/*;q=0.8"  # what a browser asks for a page
    for path in ("/f/demo/", "/f/demo/loadout", "/f/demo/loadout/hunt%2Fv1.5"):
        response = await client.get(path)
        assert (response.status_code, response.text) == (200, "<p>demo page</p>"), path
    for path in ("/f/demo/api/missing", "/f/demo/assets/missing", "/f/no/x"):
        assert (await client.get(path)).status_code == 404, path


@pytest.mark.parametrize(
    "target",
    [
        "https://evil.example/",
        "//evil.example",
        "/f/demo//evil.example",
        "/f/demo/../../api/session",
        "/f/demonstration/x",
        "/f/other/x",
        "/api/session",
        "/admin//evil.example",
        "/admin/a?b=//evil.example",
        "/admin/a%0d%0aX: y",
    ],
)
async def test_a_login_only_leads_to_known_pages(
    tmp_path: Path, twitch: FakeTwitch, pages: Path, target: str
):
    async for client in client_for(tmp_path, twitch, pages, login="redirect"):
        answer = await start_redirect(client, twitch, f"/login/twitch?next={target}")
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == "/"


async def test_redirect_login_moves_to_localhost(tmp_path: Path, twitch: FakeTwitch):
    async for client in client_for(tmp_path, twitch, login="redirect"):
        response = await client.get("/login/twitch", headers={"Host": "127.0.0.1:8092"})
        assert response.headers["location"] == "http://localhost:8092/login/twitch?next=%2F"


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"state": "forged"}, "expired"),
        ({"state": "f\u00f6rged"}, "expired"),
        ({"code": ""}, "declined"),
        ({"code": "stolen"}, "failed"),
    ],
)
async def test_a_bad_answer_logs_nobody_in(
    tmp_path: Path, twitch: FakeTwitch, change: dict[str, str], problem: str
):
    async for client in client_for(tmp_path, twitch, login="redirect"):
        answer = await start_redirect(client, twitch)
        response = await client.get("/login/callback", params=answer | change)
        assert response.headers["location"] == f"/?login={problem}"
        assert SESSION_COOKIE not in client.cookies


async def test_redirect_login_needs_the_browser_that_started_it(tmp_path: Path, twitch: FakeTwitch):
    async for client in client_for(tmp_path, twitch, login="redirect"):
        answer = await start_redirect(client, twitch)
        client.cookies.clear()
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == "/?login=expired"
        assert SESSION_COOKIE not in client.cookies


@pytest.mark.parametrize("path", ["/oauth2/token", "/oauth2/validate"])
async def test_redirect_login_says_try_again_when_twitch_fails(
    tmp_path: Path, twitch: FakeTwitch, path: str
):
    twitch.failures[path] = 503
    async for client in client_for(tmp_path, twitch, login="redirect"):
        answer = await start_redirect(client, twitch)
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == "/?login=unavailable"
        assert twitch.revoked == (["code-token"] if path == "/oauth2/validate" else [])


async def test_tokens_of_other_apps_are_refused(tmp_path: Path, twitch: FakeTwitch):
    twitch.token_client_id = "someone-elses-app"
    async for client in client_for(tmp_path, twitch, login="redirect"):
        answer = await start_redirect(client, twitch)
        response = await client.get("/login/callback", params=answer)
        assert response.headers["location"] == "/?login=failed"
        assert SESSION_COOKIE not in client.cookies


async def test_only_the_configured_login_answers(tmp_path: Path, twitch: FakeTwitch):
    async for client in client_for(tmp_path, twitch, login="redirect"):
        assert (await client.post("/api/login/device", headers=HEADERS)).status_code == 404
        assert (await client.post("/api/login/device/x", headers=HEADERS)).status_code == 404
    async for client in client_for(tmp_path, twitch, login="device_code"):
        assert (await client.get("/login/twitch")).status_code == 404
        assert (await client.get("/login/callback")).status_code == 404


async def test_the_public_name_is_trusted(tmp_path: Path, twitch: FakeTwitch):
    async for client in client_for(tmp_path, twitch, public_url=PUBLIC):
        for host, status in {"game.example": 200, "localhost": 200, "evil.example": 400}.items():
            response = await client.get("/api/session", headers={"Host": host})
            assert response.status_code == status, host


@pytest.mark.parametrize("allowed", [False, True])
async def test_admin_area_from_the_internet(tmp_path: Path, twitch: FakeTwitch, allowed: bool):
    async for client in client_for(
        tmp_path,
        twitch,
        login="redirect",
        public_url=PUBLIC,
        admins=["alice"],
        admin_from_internet=allowed,
    ):
        for base, headers, admin in [
            ("http://localhost:8092", {}, True),
            ("http://localhost:8092", {"X-Forwarded-For": "203.0.113.7"}, allowed),
            (PUBLIC, {}, allowed),
        ]:
            client.base_url = base
            client.cookies.clear()
            answer = await start_redirect(client, twitch)
            await client.get("/login/callback", params=answer)
            session = (await client.get("/api/session", headers=headers)).json()
            assert (session["viewer"]["login"], session["admin"]) == ("alice", admin)
            response = await client.get("/api/admin/menu", headers=headers)
            assert response.status_code == (200 if admin else 403)


@pytest.mark.parametrize("allowed", [False, True])
async def test_reach_tells_which_run_answers_and_whether_admins_could_enter(
    tmp_path: Path, allowed: bool
):
    settings = WebSettings(public_url=PUBLIC, admin_from_internet=allowed)
    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    app = create_app(settings, sessions, None, [], run_id="this-run")
    async with httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app)) as client:
        for base, headers, admin_open in [
            ("http://localhost:8092", {}, True),
            ("http://localhost:8092", {"X-Forwarded-For": "203.0.113.7"}, allowed),
            (PUBLIC, {}, allowed),
        ]:
            response = await client.get(f"{base}/api/reach", headers=headers)
            assert response.json() == {"run": "this-run", "admin_open": admin_open}
            assert "no-store" in response.headers["cache-control"]
    await sessions.close()


async def test_logins_are_announced(tmp_path: Path, twitch: FakeTwitch):
    seen: list[tuple[str, bool]] = []

    async def on_login(viewer: Viewer, from_internet: bool) -> None:
        seen.append((viewer.login, from_internet))

    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    settings = WebSettings(login="redirect", public_url=PUBLIC)
    async with httpx2.AsyncClient(transport=twitch.transport) as http:
        app = create_app(settings, sessions, TwitchLogin(APP, http), [], on_login=on_login)
        for base in (PUBLIC, "http://localhost:8092"):
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(transport=transport, base_url=base) as client:
                answer = await start_redirect(client, twitch)
                await client.get("/login/callback", params=answer | {"code": "stolen"})
                answer = await start_redirect(client, twitch)
                await client.get("/login/callback", params=answer)
    assert seen == [("alice", True), ("alice", False)], "successful logins only"
    await sessions.close()


def test_an_empty_public_url_is_none():
    """So an environment variable can take back what a file sets."""
    assert WebSettings(public_url="", dev_login=True).public_url is None


def test_dev_login_is_refused_on_the_internet():
    with pytest.raises(ValidationError, match="dev_login"):
        WebSettings(dev_login=True, public_url=PUBLIC)
    WebSettings(dev_login=True, public_url="http://192.168.1.5:8092")


async def test_without_client_id_only_dev_login_works(tmp_path: Path):
    async for client in client_for(tmp_path, None, dev_login=True):
        assert (await client.get("/api/session")).json()["twitch_ready"] is False
        assert (await client.post("/api/login/device", headers=HEADERS)).status_code == 409
        response = await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
        assert response.status_code == 200


async def test_game_host_serves_feature_contributions(tmp_path: Path):
    root = tmp_path / "feature"
    (root / "web").mkdir(parents=True)
    (root / "web" / "index.html").write_text("<p>pages</p>", encoding="utf-8")
    (root / "defaults.toml").write_text("", encoding="utf-8")

    def setup(ctx: FeatureContext[Any]) -> None:
        ctx.web(title="Demo", router=hello_router(), pages="web")

    definition = FeatureDefinition(key="demo", root=root, settings_model=NoSettings, setup=setup)
    (tmp_path / "config").mkdir()
    features = load_features(
        ConfigStore(tmp_path / "config", environ={}), ["demo"], {"demo": definition}
    )
    web = PlayerWeb(WebSettings(port=0, dev_login=True), TwitchApp(None), data_dir=tmp_path)
    bus = InMemoryBus()
    host = GameHost(
        bus,
        features,
        ScenarioTable(ScenariosSettings(), []),
        data_dir=tmp_path,
        web=web,
    )
    task = asyncio.create_task(host.run())
    try:
        for _ in range(200):
            if web.bound_port:
                break
            await asyncio.sleep(0.01)
        base = f"http://127.0.0.1:{web.bound_port}"
        async with httpx2.AsyncClient(base_url=base) as client:
            assert "pages" in (await client.get("/f/demo/")).text
            await client.post("/api/login/dev", json={"name": "Bob"}, headers=HEADERS)
            assert (await client.get("/f/demo/api/hello")).json() == {"hello": "Bob"}
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    assert web.bound_port is None


async def test_unfinished_request_does_not_keep_the_game_from_stopping(tmp_path: Path):
    web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
    table = ScenarioTable(ScenariosSettings(), [])
    host = GameHost(InMemoryBus(), [], table, data_dir=tmp_path, web=web)
    task = asyncio.create_task(host.run())
    async with asyncio.timeout(10):
        while web.bound_port is None:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        reader, writer = await asyncio.open_connection("127.0.0.1", web.bound_port)
        writer.write(
            b"POST /api/theme HTTP/1.1\r\nHost: localhost\r\nX-Tgame: 1\r\n"
            b"Content-Type: application/json\r\nContent-Length: 100\r\n"
            b"Expect: 100-continue\r\n\r\n"
        )
        # Sent once the route waits for the body, so the request is surely being handled.
        assert b"100 Continue" in await reader.readline()
        writer.write(b"{")
        await writer.drain()
    try:
        task.cancel()
        stopped, _ = await asyncio.wait([task], timeout=10)
        assert stopped, "the game still waits for the request"
        assert task.cancelled()
        assert web.bound_port is None
    finally:
        writer.close()
        await asyncio.gather(task, return_exceptions=True)


async def test_feature_asset_override_wins_over_packaged(tmp_path: Path):
    packaged_images = tmp_path / "pkg" / "assets" / "images"
    packaged_images.mkdir(parents=True)
    (packaged_images / "weapon.svg").write_text("packaged", encoding="utf-8")
    override_images = tmp_path / "override" / "demo" / "images"
    override_images.mkdir(parents=True)
    (override_images / "weapon.svg").write_text("override", encoding="utf-8")

    sessions = SessionStore(tmp_path / "web.sqlite3", days=1)
    contribution = WebContribution(
        feature="demo", title="Demo", assets_dir=tmp_path / "pkg" / "assets"
    )
    app = create_app(
        WebSettings(assets_override_dir=tmp_path / "override"), sessions, None, [contribution]
    )
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(transport=transport, base_url="http://localhost:8092") as client:
        assert (await client.get("/f/demo/assets/images/weapon.svg")).text == "override"
        # falls back to packaged when there is no override
        (packaged_images / "only_packaged.svg").write_text("pkg", encoding="utf-8")
        assert (await client.get("/f/demo/assets/images/only_packaged.svg")).text == "pkg"
        assert (await client.get("/f/demo/assets/images/missing.svg")).status_code == 404
        assert (await client.get("/f/other/assets/images/weapon.svg")).status_code == 404
    await sessions.close()


def test_page_url_is_built_from_web_settings(tmp_path: Path):
    web = PlayerWeb(WebSettings(port=9999), TwitchApp(None), data_dir=tmp_path)
    assert web.page_url("cards") == "http://localhost:9999/f/cards/"


def test_page_url_uses_bound_port_when_serving(tmp_path: Path):
    web = PlayerWeb(WebSettings(port=0), TwitchApp(None), data_dir=tmp_path)
    web.bound_port = 4321
    assert web.page_url("cards") == "http://localhost:4321/f/cards/"


def test_page_url_is_never_the_wildcard_address(tmp_path: Path):
    web = PlayerWeb(WebSettings(host="0.0.0.0", port=8092), TwitchApp(None), data_dir=tmp_path)
    assert web.page_url("cards") == "http://localhost:8092/f/cards/"


def test_page_url_keeps_a_specific_address(tmp_path: Path):
    settings = WebSettings(host="192.168.1.5", port=8092)
    web = PlayerWeb(settings, TwitchApp(None), data_dir=tmp_path)
    assert web.page_url("cards") == "http://192.168.1.5:8092/f/cards/"


@pytest.mark.parametrize("public_url", ["https://cards.example", "https://cards.example/"])
def test_public_url_is_for_viewers_only(tmp_path: Path, public_url: str):
    settings = WebSettings(host="0.0.0.0", port=8092, public_url=public_url)
    web = PlayerWeb(settings, TwitchApp(None), data_dir=tmp_path)
    assert web.page_url("cards") == "https://cards.example/f/cards/"
    assert web.local_url == "http://localhost:8092/"


@pytest.mark.parametrize(
    "public_url",
    [
        "192.168.1.5:8092",
        "ftp://cards.example",
        "http://0.0.0.0:8092",
        "http://[::]:8092",
        "https://cards.example/cards",
        "https://cards.example/?a=1",
    ],
)
def test_public_url_must_be_an_address_a_browser_can_open(public_url: str):
    with pytest.raises(ValidationError, match="public_url"):
        WebSettings(public_url=public_url)


@pytest.mark.parametrize(
    ("public_url", "warned"), [(None, True), ("http://192.168.1.5:8092", False)]
)
async def test_warns_when_chat_links_only_work_on_this_computer(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, public_url: str | None, warned: bool
):
    settings = WebSettings(host="0.0.0.0", port=0, public_url=public_url)
    web = PlayerWeb(settings, TwitchApp(None), data_dir=tmp_path)
    with caplog.at_level(logging.INFO, logger="tg_game"):
        async with web.serving([]):
            assert f"Player page at http://localhost:{web.bound_port}/" in caplog.text
    assert ("set public_url" in caplog.text) is warned
