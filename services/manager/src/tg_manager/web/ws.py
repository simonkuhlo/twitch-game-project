"""``/ws``: one WebSocket per page with history, state snapshots, bus messages and log lines.

See :data:`tg_manager.api.UiMessage` for what is sent. Each page reads from its own bounded
queue (``Manager.listen``), so a slow tab misses updates instead of slowing the bus (#35).
"""

import asyncio
import contextlib
from collections.abc import AsyncGenerator

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from tg_manager.api import History
from tg_manager.manager import Manager
from tg_runtime import accept_same_origin


def ws_router(manager: Manager) -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws")
    async def updates(socket: WebSocket) -> None:  # pyright: ignore[reportUnusedFunction]
        if not await accept_same_origin(socket):
            return
        queue = manager.listen()
        try:
            await socket.send_text(History(entries=manager.history).model_dump_json())
            await socket.send_text(manager.snapshot().model_dump_json())
            async with _closing_on_disconnect(socket) as closed:
                while not closed.is_set():
                    getting = asyncio.ensure_future(queue.get())
                    waiting = asyncio.ensure_future(closed.wait())
                    done, _ = await asyncio.wait(
                        [getting, waiting], return_when=asyncio.FIRST_COMPLETED
                    )
                    waiting.cancel()
                    if getting in done:
                        await socket.send_text(getting.result().model_dump_json())
                    else:
                        getting.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            manager.unlisten(queue)

    return router


@contextlib.asynccontextmanager
async def _closing_on_disconnect(socket: WebSocket) -> AsyncGenerator[asyncio.Event]:
    """An event set when the page goes away. Reading is the only way to notice that."""
    closed = asyncio.Event()

    async def read() -> None:
        with contextlib.suppress(WebSocketDisconnect):
            while True:
                await socket.receive_text()
        closed.set()

    reader = asyncio.create_task(read())
    try:
        yield closed
    finally:
        reader.cancel()
