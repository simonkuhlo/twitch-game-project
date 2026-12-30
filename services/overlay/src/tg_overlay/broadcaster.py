"""Sends messages to the open pages of an overlay."""

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import BaseModel

logger = logging.getLogger(__name__)

MAX_WAITING = 1000
"""Messages a page may be behind before it is disconnected."""


class _Page:
    """One connected overlay page and what still has to be sent to it."""

    def __init__(self, socket: WebSocket) -> None:
        self.socket = socket
        self.waiting: asyncio.Queue[BaseModel] = asyncio.Queue(MAX_WAITING)
        self.writer = asyncio.create_task(self._write())

    async def _write(self) -> None:
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):  # the page is gone
            while True:
                message = await self.waiting.get()
                await self.socket.send_json(message.model_dump(mode="json"))


class Broadcaster:
    """Keeps track of connected overlay pages and sends them messages.

    Every page has a queue of its own: messages arrive in order, and a page that hangs holds up
    neither the others nor whoever sends."""

    def __init__(
        self,
        greeting: Callable[[], BaseModel] | None = None,
        on_change: Callable[[int], Awaitable[None]] | None = None,
    ) -> None:
        """``greeting`` makes the first message for a page that connects, if it needs one.
        ``on_change`` is told the number of pages whenever it changes."""
        self._pages: set[_Page] = set()
        self._greeting = greeting
        self._on_change = on_change

    @property
    def connection_count(self) -> int:
        return len(self._pages)

    async def serve(self, socket: WebSocket) -> None:
        """Send everything to an accepted socket, until it closes or can't keep up."""
        page = _Page(socket)
        # No await between these two: the page misses nothing and gets nothing twice.
        if self._greeting is not None:
            page.waiting.put_nowait(self._greeting())
        self._pages.add(page)
        reader = asyncio.create_task(_until_closed(socket))
        try:
            await self._changed()
            await asyncio.wait((reader, page.writer), return_when=asyncio.FIRST_COMPLETED)
        finally:
            # Nothing to wait for: this may be cancelled again, and the page has to go anyway.
            reader.cancel()
            page.writer.cancel()
            self._pages.discard(page)
            await self._changed()

    async def _changed(self) -> None:
        if self._on_change is not None:
            await self._on_change(self.connection_count)

    def send(self, message: BaseModel) -> None:
        for page in self._pages:
            try:
                page.waiting.put_nowait(message)
            except asyncio.QueueFull:
                if not page.writer.cancelling():
                    logger.warning("An overlay page can't keep up; disconnecting it")
                    page.writer.cancel()  # it connects again and gets the current state


async def _until_closed(socket: WebSocket) -> None:
    try:
        while True:
            await socket.receive_text()  # we never expect messages; this detects closing
    except WebSocketDisconnect:
        pass
