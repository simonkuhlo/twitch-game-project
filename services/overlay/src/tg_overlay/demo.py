"""The demo overlay: countdowns, to try feature overlays and stages without any feature.

The smallest example of an overlay: book the stage, show something with a clock that can be
paused, clear it. Several countdowns take turns, because they share a stage.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable

from tg_runtime import EventBus, Overlay, ShowCancelledError, Stages, Stopwatch

logger = logging.getLogger(__name__)

LEAVES_S = 1.2
"""The stage is kept until the page, which is a little behind, has faded it out."""


class Demo:
    def __init__(self, bus: EventBus, stages: Stages, overlay: str) -> None:
        self._key = overlay
        self._overlay = Overlay(bus, overlay)
        self._stages = stages
        self._watch = Stopwatch()
        self._changed = asyncio.Event()
        self._shown = False
        self._over = False
        self._started = 0
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def shown(self) -> bool:
        """Whether a countdown is on the stage."""
        return self._shown

    def start(self, seconds: float) -> None:
        """Count down from ``seconds`` as soon as it is this one's turn."""
        self._started += 1
        title = f"Demo {self._started}"
        task = asyncio.create_task(self._run(title, seconds), name=f"{self._key}.{self._started}")
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def pause(self) -> None:
        if self._shown and self._watch.running:
            self._watch.pause()
            await self._show_paused()

    async def resume(self) -> None:
        if self._shown and not self._watch.running:
            self._watch.resume()
            await self._show_paused()

    def end(self) -> None:
        """End the countdown that is shown. The next one begins."""
        self._over = True
        self._changed.set()

    async def _show_paused(self) -> None:
        self._changed.set()
        running = self._watch.running
        await self._overlay.update({"paused": not running}, clock=self._watch.clock())

    async def _run(self, title: str, seconds: float) -> None:
        try:
            async with self._stages.book(self._key, title):
                await self._count_down(title, seconds)
        except ShowCancelledError as error:
            logger.info("%s", error)

    async def _count_down(self, title: str, seconds: float) -> None:
        self._watch = Stopwatch()
        self._shown, self._over = True, False
        try:
            state = {"title": title, "seconds": seconds, "paused": False}
            await self._overlay.show(state, clock=self._watch.clock())
            await self._until(lambda: self._over or self._watch.time >= seconds, seconds)
        finally:
            self._shown = False
            await self._overlay.clear()
        await asyncio.sleep(LEAVES_S)

    async def _until(self, over: Callable[[], bool], seconds: float) -> None:
        while not over():
            self._changed.clear()
            left = seconds - self._watch.time if self._watch.running else None
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(left):
                    await self._changed.wait()
