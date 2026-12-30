import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from pydantic import BaseModel

from tg_contracts import StageChanged
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    FeatureDefinition,
    InMemoryBus,
    LoadedFeature,
    ShowCancelledError,
    StageBusyError,
    Stages,
    stages_of,
)

STAGES = {"cards.fight": "main", "dice.table": "main", "cards.packs": "side"}


class Shows:
    """Runs shows in tasks of their own and notes when they begin and end."""

    def __init__(self) -> None:
        self.bus = InMemoryBus()
        self.stages = Stages(self.bus, STAGES)
        self.log: list[str] = []
        self.changes: list[StageChanged] = []
        self.bus.subscribe(StageChanged, self._record)
        self.tasks: list[asyncio.Task[None]] = []

    async def _record(self, event: StageChanged) -> None:
        self.changes.append(event)

    def start(
        self, title: str, overlay: str = "cards.fight", max_wait: float | None = None
    ) -> tuple[asyncio.Task[None], asyncio.Event]:
        """Returns the task and what ends the show."""
        over = asyncio.Event()

        async def show() -> None:
            async with self.stages.book(overlay, title, max_wait=max_wait):
                self.log.append(f"{title} begins")
                try:
                    await over.wait()
                finally:
                    self.log.append(f"{title} ends")

        task = asyncio.create_task(show())
        self.tasks.append(task)
        return task, over

    async def now(self, stage: str = "main") -> StageChanged:
        await asyncio.sleep(0)
        await self.stages.settled()
        return [c for c in self.changes if c.stage == stage][-1]


@pytest.fixture
async def shows() -> AsyncIterator[Shows]:
    async with asyncio.timeout(10):
        running = Shows()
        yield running
        for task in running.tasks:
            task.cancel()
        await asyncio.gather(*running.tasks, return_exceptions=True)


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def test_shows_on_a_stage_take_turns_in_the_order_they_came(shows: Shows):
    first, first_over = shows.start("A")
    second, second_over = shows.start("B", "dice.table")
    shows.start("C")
    await settle()
    assert shows.log == ["A begins"]
    assert shows.stages.is_busy("dice.table")
    now = await shows.now()
    assert now.running is not None
    assert (now.running.title, now.running.overlay) == ("A", "cards.fight")
    assert [show.title for show in now.waiting] == ["B", "C"]

    first_over.set()
    await first
    await settle()
    assert shows.log == ["A begins", "A ends", "B begins"]
    second_over.set()
    await second
    await settle()
    assert shows.log[-1] == "C begins"


async def test_shows_on_different_stages_overlap(shows: Shows):
    shows.start("fight")
    shows.start("pack", "cards.packs")
    await settle()
    assert shows.log == ["fight begins", "pack begins"]


async def test_the_stage_is_free_after_an_error_and_after_a_cancelled_task(shows: Shows):
    with pytest.raises(ValueError, match="oops"):
        async with shows.stages.book("cards.fight", "A"):
            raise ValueError("oops")
    task, _ = shows.start("B")
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):  # not by the streamer: a normal cancellation
        await task
    assert not shows.stages.is_busy("cards.fight")
    assert (await shows.now()).running is None


async def test_who_gives_up_waiting_does_not_hold_up_the_others(shows: Shows):
    _, first_over = shows.start("A")
    await settle()
    impatient, _ = shows.start("B", max_wait=0.01)
    leaving, _ = shows.start("C")
    shows.start("D")
    await settle()
    leaving.cancel()
    with pytest.raises(StageBusyError):
        await impatient
    first_over.set()
    await settle()
    assert shows.log == ["A begins", "A ends", "D begins"]


async def test_without_waiting(shows: Shows):
    async with shows.stages.book("cards.fight", "A", max_wait=0):
        busy, _ = shows.start("B", max_wait=0)
        with pytest.raises(StageBusyError):
            await busy


async def test_booking_twice_fails_instead_of_waiting_forever(shows: Shows):
    async with shows.stages.book("cards.fight", "A"):
        for overlay in ("dice.table", "cards.packs"):
            with pytest.raises(RuntimeError, match="book only once"):
                async with shows.stages.book(overlay, "B"):
                    pass
    assert not shows.stages.is_busy("cards.fight")


async def test_the_streamer_cancels_a_show(shows: Shows):
    cancelled, _ = shows.start("A")
    shows.start("B")
    running = (await shows.now()).running
    assert running is not None
    assert not shows.stages.cancel("main", "another one")
    assert not shows.stages.cancel("nowhere", running.show)
    assert shows.stages.cancel("main", running.show)
    assert not shows.stages.cancel("main", running.show), "already on its way"
    with pytest.raises(ShowCancelledError, match="A"):
        await cancelled
    await settle()
    assert shows.log == ["A begins", "A ends", "B begins"], "it cleaned up first"


async def test_who_cancels_a_show_does_not_stop_its_task(shows: Shows):
    """E.g. a queue that goes on with the next replay."""

    async def queue() -> str:
        try:
            async with shows.stages.book("cards.fight", "A"):
                await asyncio.sleep(60)
        except ShowCancelledError:
            await asyncio.sleep(0.01)
            return "went on"
        return "not cancelled"

    task = asyncio.create_task(queue())
    running = (await shows.now()).running
    assert running is not None
    shows.stages.cancel("main", running.show)
    assert await task == "went on"


async def test_cancelling_a_show_that_ends_at_the_same_moment(shows: Shows):
    """The cancellation must not hit what the task does afterwards."""

    async def show() -> None:
        async with shows.stages.book("cards.fight", "A"):
            running = (await shows.now()).running
            assert running is not None
            shows.stages.cancel("main", running.show)

    with pytest.raises(ShowCancelledError):
        await show()
    await asyncio.sleep(0.01)


async def test_cancelled_right_when_its_turn_came(shows: Shows):
    async with shows.stages.book("cards.fight", "A"):
        second, _ = shows.start("B")
        await settle()
        show = (await shows.now()).waiting[0].show
    # B has the stage, but its task didn't run yet.
    assert shows.stages.cancel("main", show)
    with pytest.raises(ShowCancelledError):
        await second
    assert "B begins" not in shows.log


async def test_the_streamer_and_the_host_cancel_together(shows: Shows):
    task, _ = shows.start("A")
    running = (await shows.now()).running
    assert running is not None
    shows.stages.cancel("main", running.show)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):  # the host's wish counts: the task has to stop
        await task


async def test_closing_ends_everything(shows: Shows):
    tasks = [shows.start(title)[0] for title in "AB"]
    await settle()
    shows.stages.close()
    results = await asyncio.gather(*tasks, return_exceptions=True)
    assert [type(result) for result in results] == [ShowCancelledError] * 2
    assert shows.log == ["A begins", "A ends"]


# --- what features use ---------------------------------------------------------------------


class NoSettings(BaseModel):
    pass


def load(root: Path, key: str, stage: str = "") -> LoadedFeature[NoSettings]:
    (root / key).mkdir()
    (root / key / "defaults.toml").write_text(
        f'[overlays.fight]\nscript = "fight.js"\n{stage}', encoding="utf-8"
    )

    def setup(ctx: FeatureContext[NoSettings]) -> None:
        pass

    return FeatureDefinition(key=key, root=root / key, settings_model=NoSettings, setup=setup).load(
        ConfigStore(root / "config", environ={})
    )


async def test_features_share_the_default_stage(tmp_path: Path):
    cards, dice = load(tmp_path, "cards"), load(tmp_path, "dice")
    alone = load(tmp_path, "alone", 'stage = "corner"')
    assert stages_of([cards, dice, alone]) == {
        "cards.fight": "main",
        "dice.fight": "main",
        "alone.fight": "corner",
    }
    bus = InMemoryBus()
    stages = Stages(bus, stages_of([cards, dice, alone]))
    first, second, third = (FeatureContext(f, bus, stages=stages) for f in (cards, dice, alone))
    async with first.stage("fight", "A"):
        assert second.stage_is_busy("fight")
        assert not third.stage_is_busy("fight")
    assert not second.stage_is_busy("fight")
    with pytest.raises(ConfigError, match="no overlay 'nope'"):
        first.stage("nope", "A")
