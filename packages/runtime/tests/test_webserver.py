"""The hardening every web server shares (decisions #34, #59, #77)."""

import asyncio
import socket
import struct
import sys

import httpx2
import pytest
from fastapi import FastAPI, WebSocket
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tg_runtime import (
    CSRF_HEADER,
    KIT_URL,
    EmbeddedServer,
    accept_same_origin,
    harden,
    is_loopback,
    is_wildcard,
    local_url,
    mount_kit,
)


def make_app(tmp_path_factory: pytest.TempPathFactory, host: str) -> FastAPI:
    static = tmp_path_factory.mktemp("static")
    (static / "app.js").write_text("// js", encoding="utf-8")
    app = FastAPI()
    harden(app, host=host)

    @app.get("/page")
    async def page() -> PlainTextResponse:  # pyright: ignore[reportUnusedFunction]
        return PlainTextResponse("page")

    @app.post("/change")
    async def change() -> PlainTextResponse:  # pyright: ignore[reportUnusedFunction]
        return PlainTextResponse("changed")

    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        if await accept_same_origin(socket):
            await socket.send_text("hello")
            await socket.close()

    app.mount("/static", StaticFiles(directory=static))
    return app


@pytest.fixture
def client(tmp_path_factory: pytest.TempPathFactory) -> TestClient:
    return TestClient(make_app(tmp_path_factory, "127.0.0.1"), base_url="http://127.0.0.1")


def test_changes_need_the_header(client: TestClient):
    response = client.post("/change")
    assert response.status_code == 403
    assert response.json() == {"detail": f"missing {CSRF_HEADER} header"}
    assert client.post("/change", headers={CSRF_HEADER: ""}).text == "changed", "empty counts"
    assert client.get("/page").status_code == 200, "reading needs no header"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_loopback_names_are_trusted(client: TestClient, host: str):
    assert client.get("/page", headers={"Host": host}).status_code == 200


def test_foreign_host_names_are_refused_on_loopback(client: TestClient):
    assert client.get("/page", headers={"Host": "evil.example"}).status_code == 400


def test_extra_names_can_be_trusted_on_loopback():
    app = FastAPI()
    harden(app, host="127.0.0.1", trusted_names=["game.example"])
    client = TestClient(app, base_url="http://127.0.0.1")
    for host, status in {"game.example": 404, "127.0.0.1": 404, "evil.example": 400}.items():
        assert client.get("/", headers={"Host": host}).status_code == status, host


def test_any_host_name_when_bound_to_another_address(tmp_path_factory: pytest.TempPathFactory):
    client = TestClient(make_app(tmp_path_factory, "0.0.0.0"), base_url="http://192.168.1.5")
    assert client.get("/page", headers={"Host": "mypc.local"}).status_code == 200


def test_static_files_revalidate(client: TestClient):
    assert client.get("/static/app.js").headers["cache-control"] == "no-cache"
    assert "cache-control" not in client.get("/page").headers


def test_websockets_from_this_origin_or_without_origin(client: TestClient):
    for headers in ({}, {"Origin": "http://127.0.0.1"}):
        with client.websocket_connect("ws://127.0.0.1/ws", headers=headers) as socket:
            assert socket.receive_text() == "hello"


def test_websockets_from_other_origins_are_closed(client: TestClient):
    with (
        pytest.raises(WebSocketDisconnect) as closed,
        client.websocket_connect("ws://127.0.0.1/ws", headers={"Origin": "http://evil.example"}),
    ):
        pass
    assert closed.value.code == 1008


def test_is_loopback():
    assert is_loopback("127.0.0.1")
    assert not is_loopback("0.0.0.0")


def test_is_wildcard():
    assert is_wildcard("0.0.0.0")
    assert not is_wildcard("127.0.0.1")
    assert not is_wildcard("192.168.1.5")


@pytest.mark.parametrize(
    ("host", "url"),
    [
        ("127.0.0.1", "http://localhost:8092/"),
        ("localhost", "http://localhost:8092/"),
        ("0.0.0.0", "http://localhost:8092/"),
        ("::", "http://localhost:8092/"),
        ("192.168.1.5", "http://192.168.1.5:8092/"),
    ],
)
def test_local_url_can_be_opened_on_this_machine(host: str, url: str):
    assert local_url(host, 8092) == url


async def test_embedded_server_serves_on_a_free_port(tmp_path_factory: pytest.TempPathFactory):
    server = EmbeddedServer(make_app(tmp_path_factory, "127.0.0.1"), host="127.0.0.1", port=0)
    async with server:
        assert server.port
        async with httpx2.AsyncClient() as http:
            response = await http.get(f"http://127.0.0.1:{server.port}/page")
        assert response.text == "page"
    assert server.port is None


async def test_embedded_server_reports_a_taken_port(tmp_path_factory: pytest.TempPathFactory):
    app = make_app(tmp_path_factory, "127.0.0.1")
    async with EmbeddedServer(app, host="127.0.0.1", port=0) as first:
        assert first.port is not None
        with pytest.raises(OSError):  # noqa: PT011 (the message differs per OS)
            async with EmbeddedServer(app, host="127.0.0.1", port=first.port):
                pass


def drop_connections(port: int, count: int) -> None:
    """Open connections and reset them at once, as a client that vanishes does."""
    # struct linger {on, seconds}: two shorts on Windows, two ints elsewhere.
    reset_on_close = struct.pack("hh" if sys.platform == "win32" else "ii", 1, 0)
    for _ in range(count):
        try:
            client = socket.create_connection(("127.0.0.1", port), timeout=1)
        except OSError:
            continue  # a full queue on a slow computer; the request afterwards decides
        client.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, reset_on_close)
        client.close()


async def test_dropped_connections_do_not_stop_the_server(
    tmp_path_factory: pytest.TempPathFactory,
):
    """#358: on Windows, asyncio's own servers close the listening socket after one of these."""
    app = make_app(tmp_path_factory, "127.0.0.1")
    async with EmbeddedServer(app, host="127.0.0.1", port=0, graceful_timeout=1) as server:
        assert server.port is not None
        drops = (asyncio.to_thread(drop_connections, server.port, 25) for _ in range(8))
        await asyncio.gather(*drops)
        async with httpx2.AsyncClient() as http:
            response = await http.get(f"http://127.0.0.1:{server.port}/page")
        assert response.text == "page"


async def test_failed_accepts_do_not_stop_the_server(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
):
    """The same without depending on timing or Windows."""
    loop = asyncio.get_running_loop()
    accept = loop.sock_accept
    failures = 3

    async def failing_accept(listener: socket.socket) -> tuple[socket.socket, object]:
        nonlocal failures
        if failures:
            failures -= 1
            raise OSError("The specified network name is no longer available")
        return await accept(listener)

    monkeypatch.setattr(loop, "sock_accept", failing_accept)
    app = make_app(tmp_path_factory, "127.0.0.1")
    async with EmbeddedServer(app, host="127.0.0.1", port=0) as server:
        async with httpx2.AsyncClient() as http:
            response = await http.get(f"http://127.0.0.1:{server.port}/page")
        assert response.text == "page"
        assert failures == 0


def test_mount_kit_serves_the_frontend_kit(tmp_path_factory: pytest.TempPathFactory):
    app = FastAPI()
    harden(app, host="127.0.0.1")
    mount_kit(app)
    client = TestClient(app, base_url="http://127.0.0.1")
    for name in ("kit.js", "api.js", "socket.js", "components.js", "vendor/htm-preact.js"):
        response = client.get(f"{KIT_URL}/{name}")
        assert response.status_code == 200, name
        assert response.headers["cache-control"] == "no-cache"
