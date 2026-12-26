"""Boss fights: sign-up, joining late, the fight in step with the clock, and the redemptions."""

import asyncio
import random
import sqlite3
import sys
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from tg_contracts import (
    ActionTriggered,
    ChannelPointTrigger,
    CompleteRedemption,
    LiveCueEnded,
    LiveCueStarted,
    LiveCueUpdated,
    Message,
    SendChatMessage,
    ServiceStateChanged,
    Viewer,
)
from tg_feature_cards import CardsSettings, feature, store
from tg_feature_cards.bosses.fight import BossFightRefused, BossFights, setup_boss_fights
from tg_feature_cards.bosses.settings import BossFightOverlayTexts, BossFightTexts
from tg_feature_cards.collections.library import assemble_feature
from tg_feature_cards.duels.queue import ArenaFull, ReplayQueue
from tg_feature_cards.replies import Replies
from tg_runtime import ConfigError, ConfigStore, FeatureContext, InMemoryBus, merge_patch

ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob", display_name="Bob")
CAROL = Viewer(id="3", login="carol", display_name="Carol")

CONFIG = """
[live_cues.boss_fight]
buffer_ms = 0
[settings]
starter_cards = { "demo/pocket_pistol" = 1 }
[settings.boss_fight]
boss = "demo/survivor"
sign_up_seconds = 30
overlay = { outro_ms = 0 }
"""
"""The boss has no weapon, so the viewers win. Every new player has one. The result isn't shown
for any time, so the clock can stand still after the fight."""
ARMED_BOSS = CONFIG + 'loadout = { weapons = ["demo/heirloom_rifle"] }\n'


class Clock:
    """A clock that only goes on when the test says so."""

    def __init__(self) -> None:
        self.time = 0.0

    def now(self) -> float:
        return self.time

    async def sleep(self, seconds: float) -> None:
        until = self.time + seconds
        while self.time < until:  # noqa: ASYNC110 - the time is the test's
            await asyncio.sleep(0)


class Lair:
    """The feature with a boss, on a clock of its own."""

    def __init__(self, tmp_path: Path, environ: dict[str, str], config: str) -> None:
        folder = tmp_path / "config" / "features"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cards.toml").write_text(config, encoding="utf-8")
        loaded = feature.load(
            ConfigStore(tmp_path / "config", environ=environ), data_dir=tmp_path / "data"
        )
        self.clock = Clock()
        self.bus = InMemoryBus()
        self.ctx = FeatureContext[CardsSettings](loaded, self.bus, data_dir=tmp_path / "data")
        self.db_path = tmp_path / "data" / "cards.sqlite3"
        self.chat: list[str] = []
        self.completed: dict[str, str] = {}

        async def on_chat(message: SendChatMessage) -> None:
            self.chat.append(message.text)

        async def on_complete(message: CompleteRedemption) -> None:
            assert message.redemption_id not in self.completed, "completed twice"
            self.completed[message.redemption_id] = message.outcome

        self.bus.subscribe(SendChatMessage, on_chat)
        self.bus.subscribe(CompleteRedemption, on_complete)
        feature.setup(self.ctx)

    async def trigger(self, action: str, viewer: Viewer, redemption: str | None = None) -> None:
        event = ActionTriggered(
            action=f"cards.{action}",
            viewer=viewer,
            source="channel_points",
            redemption_id=redemption,
        )
        await self.ctx.handlers[event.action](event)

    async def join(self, viewer: Viewer) -> None:
        """With a redemption called like the viewer's login."""
        await self.trigger("join_boss_fight", viewer, viewer.login)

    async def open(self) -> None:
        await self.trigger("open_boss_fight", ALICE)
        await self.until_chat("appears")

    async def start(self, *viewers: Viewer) -> None:
        """A running fight of ``viewers``. The clock stands still, so nothing happens in it."""
        await self.open()
        for viewer in viewers:
            await self.join(viewer)
        await self.pass_time(30.1)
        await self.until_chat("begins")

    async def twitch_stops(self) -> None:
        await self.bus.publish(ServiceStateChanged(service="twitch", state="stopping"))

    def disarm(self, viewer: Viewer) -> None:
        with sqlite3.connect(self.db_path) as db:
            db.execute("DELETE FROM loadouts WHERE player_id = ?", (viewer.id,))

    def can(self, action: str) -> bool:
        return f"cards.{action}" not in self.ctx.switched_off

    async def pass_time(self, seconds: float) -> None:
        """In small steps, with time in between for everything that waits."""
        end = self.clock.time + seconds
        while self.clock.time < end:
            self.clock.time = min(self.clock.time + 0.1, end)
            for _ in range(3):
                await asyncio.sleep(0)

    async def until(self, condition: Callable[[], object]) -> None:
        """Without the clock going on."""
        async with asyncio.timeout(10):
            while not condition():  # noqa: ASYNC110 - simplest in tests
                await asyncio.sleep(0.001)

    async def until_chat(self, part: str, *, passing: bool = False) -> str:
        """``passing``: the clock goes on meanwhile."""
        async with asyncio.timeout(10):
            while not (found := [text for text in self.chat if part in text]):
                if passing:
                    await self.pass_time(0.5)
                await asyncio.sleep(0.001)
        return found[0]


type MakeLair = Callable[[str], Lair]


@pytest.fixture
async def make_lair(
    tmp_path: Path, data_dir: Path, environ: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> AsyncGenerator[MakeLair]:
    lairs: list[Lair] = []

    def make(config: str) -> Lair:
        clock = Clock()
        monkeypatch.setattr(
            sys.modules["tg_feature_cards.feature"],  # the package has a `feature` too
            "setup_boss_fights",
            partial(setup_boss_fights, rng=random.Random(1), now=clock.now, sleep=clock.sleep),
        )
        lair = Lair(tmp_path, environ, config)
        lair.clock = clock
        lairs.append(lair)
        return lair

    yield make
    for lair in lairs:
        await lair.ctx.close()


async def test_a_fight_from_sign_up_to_result(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    assert lair.can("open_boss_fight")
    assert not lair.can("join_boss_fight")

    await lair.trigger("open_boss_fight", CAROL, "opening")
    assert lair.completed == {"opening": "fulfilled"}
    assert not lair.can("open_boss_fight")
    assert lair.can("join_boss_fight")
    await lair.join(ALICE)
    await lair.join(BOB)
    await lair.pass_time(29)
    assert not any("begins" in text for text in lair.chat)

    await lair.until_chat("Fighters: 2", passing=True)
    assert lair.can("join_boss_fight"), "joining late is possible"
    assert lair.completed == {"opening": "fulfilled"}, "held until the fight has ended"
    result = await lair.until_chat("defeated", passing=True)
    assert result == "🏆 Survivor is defeated! Still standing: Alice, Bob."
    await lair.until(lambda: lair.can("open_boss_fight"))
    assert lair.completed == {"opening": "fulfilled", "alice": "fulfilled", "bob": "fulfilled"}
    assert not lair.can("join_boss_fight")


async def test_the_fight_goes_along_with_the_clock(make_lair: MakeLair):
    lair = make_lair(CONFIG.replace("sign_up_seconds", "time_limit = 5\nsign_up_seconds"))
    await lair.start(ALICE)
    before = len(lair.chat)
    for _ in range(200):  # plenty of steps, but no time
        await asyncio.sleep(0)
    await lair.pass_time(4)
    assert len(lair.chat) == before
    assert await lair.until_chat("Time is up", passing=True) == (
        "⏳ Time is up: Survivor got away."
    )


async def test_the_boss_can_win(make_lair: MakeLair):
    lair = make_lair(ARMED_BOSS)
    await lair.start(ALICE)
    text = await lair.until_chat("has defeated", passing=True)
    assert text == "💀 Survivor has defeated all 1 fighters."
    await lair.until(lambda: lair.completed == {"alice": "fulfilled"})


async def test_joining_late_once(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.start(ALICE)
    await lair.join(BOB)
    await lair.trigger("join_boss_fight", BOB, "again")
    assert lair.completed == {"again": "canceled"}
    assert lair.chat[-1] == "Bob, you can join a boss fight only once."
    assert "Alice, Bob" in await lair.until_chat("Still standing", passing=True)


async def test_a_full_fight_offers_no_more_places(make_lair: MakeLair):
    lair = make_lair(CONFIG + "max_fighters = 2\n")
    await lair.open()
    await asyncio.gather(*(lair.join(viewer) for viewer in (ALICE, BOB, CAROL)))
    assert list(lair.completed.values()) == ["canceled"]
    assert lair.chat[-1].endswith("this boss fight is full.")
    assert not lair.can("join_boss_fight")


async def test_nobody_signs_up(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.open()
    await lair.until_chat("Nobody dares to fight Survivor.", passing=True)
    await lair.until(lambda: lair.can("open_boss_fight"))
    assert not lair.can("join_boss_fight")


async def test_who_has_no_weapon_does_not_fight(make_lair: MakeLair):
    lair = make_lair(CONFIG.replace('"demo/pocket_pistol" = 1', ""))
    await lair.open()
    await lair.join(ALICE)
    assert lair.completed == {"alice": "canceled"}
    assert lair.chat[-1] == "Alice, you need a weapon equipped to fight."


async def test_who_unequips_during_the_sign_up_is_refunded_and_may_come_back(
    make_lair: MakeLair,
):
    lair = make_lair(CONFIG + "max_fighters = 2\n")
    await lair.open()
    await lair.join(ALICE)
    await lair.join(BOB)
    with sqlite3.connect(lair.db_path) as db:
        saved = db.execute("SELECT * FROM loadouts WHERE player_id = '1'").fetchall()
        lair.disarm(ALICE)
    await lair.until_chat("Fighters: 1", passing=True)
    await lair.until(lambda: lair.completed == {"alice": "canceled"})
    assert lair.can("join_boss_fight"), "there is a free place again"

    with sqlite3.connect(lair.db_path) as db:
        places = ", ".join("?" * len(saved[0]))
        db.executemany(f"INSERT INTO loadouts VALUES ({places})", saved)
    await lair.trigger("join_boss_fight", ALICE, "second")
    assert "second" not in lair.completed


async def test_nobody_can_join_without_a_fight(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.join(ALICE)  # the reward was still visible
    assert lair.completed == {"alice": "canceled"}
    assert lair.chat == ["Alice, there is no boss fight you could join right now."]


async def test_only_one_fight_at_a_time(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.trigger("open_boss_fight", ALICE, "first")
    await lair.trigger("open_boss_fight", BOB, "second")
    assert lair.completed == {"first": "fulfilled", "second": "canceled"}


@pytest.mark.parametrize("running", [False, True])
async def test_joins_are_refunded_before_twitch_stops(make_lair: MakeLair, running: bool):
    lair = make_lair(CONFIG)
    if running:
        await lair.start(ALICE)
    else:
        await lair.open()
        await lair.join(ALICE)
    joining = asyncio.create_task(lair.join(BOB))
    await asyncio.sleep(0)  # still reading Bob's cards
    await lair.bus.publish(ServiceStateChanged(service="overlay", state="stopping"))
    assert lair.completed == {}
    await lair.twitch_stops()
    assert lair.completed == {"alice": "canceled", "bob": "canceled"}

    await joining  # only Twitch was restarted: the fight goes on, nothing is completed twice
    await lair.until_chat("Still standing: Alice, Bob", passing=True)
    await lair.until(lambda: lair.can("open_boss_fight"))


async def test_a_failed_fight_is_refunded(make_lair: MakeLair, monkeypatch: pytest.MonkeyPatch):
    def fail(*_: object) -> None:
        raise RuntimeError("broken")

    lair = make_lair(CONFIG)
    await lair.start(ALICE)
    monkeypatch.setattr("tg_feature_cards.domain.combat.engine.Combat.advance", fail)
    await lair.until_chat("is cancelled", passing=True)
    assert lair.completed == {"alice": "canceled"}
    await lair.until(lambda: lair.can("open_boss_fight"))


async def test_the_fight_does_not_wait_for_twitch(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    stuck = asyncio.Event()

    async def slow_chat(message: Message) -> None:
        if isinstance(message, SendChatMessage) and "begins" in message.text:
            stuck.set()
            await asyncio.sleep(3600)

    lair.bus.subscribe(Message, slow_chat)  # publishing waits for it
    await lair.start(ALICE)
    assert stuck.is_set()
    await lair.until_chat("Still standing", passing=True)


# --- Duels -------------------------------------------------------------------------------

DUEL_ACTIONS = ("duel", "accept_duel", "decline_duel")


async def test_there_are_no_duels_from_sign_up_to_the_end(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.trigger("duel", ALICE, "duel")  # waits
    await lair.trigger("open_boss_fight", CAROL)
    assert lair.completed == {"duel": "canceled"}
    assert not any(lair.can(action) for action in DUEL_ACTIONS)
    assert lair.can("duel_stats")

    await lair.join(ALICE)
    await lair.until_chat("begins", passing=True)
    assert not any(lair.can(action) for action in DUEL_ACTIONS)
    await lair.until_chat("Still standing", passing=True)
    await lair.until(lambda: all(lair.can(action) for action in DUEL_ACTIONS))

    await lair.trigger("accept_duel", BOB)  # the cancelled challenge doesn't come back
    assert lair.chat[-1] == "Bob, there is no challenge for you right now."


async def test_duels_come_back_if_nobody_signs_up(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    await lair.open()
    await lair.until_chat("Nobody dares", passing=True)
    await lair.until(lambda: all(lair.can(action) for action in DUEL_ACTIONS))


async def test_who_asks_for_a_duel_while_the_sign_up_opens_is_refunded(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    asking = asyncio.create_task(lair.trigger("duel", ALICE, "duel"))
    await asyncio.sleep(0)  # still reading Alice's cards
    await lair.open()
    await asking
    assert lair.completed == {"duel": "canceled"}
    assert "Alice, there are no duels during a boss fight." in lair.chat


async def test_the_fight_starts_after_the_last_duel_replay(make_lair: MakeLair):
    lair = make_lair(
        CONFIG + "[settings.duels]\ncooldown = 0\n"
        "[settings.duels.replay]\nspeed = 1000\nintro_ms = 500\noutro_ms = 0"
    )
    await lair.trigger("duel", ALICE)
    await lair.trigger("duel", BOB)  # matched
    await lair.trigger("duel", ALICE)
    await lair.trigger("duel", CAROL)  # its replay waits for the first one
    await lair.open()
    await lair.join(ALICE)
    await lair.pass_time(30)
    await lair.until_chat("starts as soon as the last duel is over")
    await lair.join(BOB)  # signing up is still possible
    await lair.until_chat("Fighters: 2", passing=True)

    def results(text: str) -> bool:
        return " defeats " in text or "fight to a draw" in text

    ends = [i for i, text in enumerate(lair.chat) if results(text)]
    [start] = [i for i, text in enumerate(lair.chat) if "Fighters: 2" in text]
    assert len(ends) == 2
    assert max(ends) < start


async def test_a_broken_replay_does_not_keep_the_fight_from_starting(
    make_lair: MakeLair, monkeypatch: pytest.MonkeyPatch
):
    lair = make_lair(CONFIG)

    async def fail(*_: object, **__: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(lair.ctx, "play_cue", fail)
    await lair.trigger("duel", ALICE)
    await lair.trigger("duel", BOB)
    await lair.start(ALICE)


async def test_no_previews_during_a_boss_fight():
    ctx = cast(FeatureContext[CardsSettings], None)  # not used before a replay plays
    queue = ReplayQueue(ctx, Replies(ctx), max_waiting=3)
    queue.previews_allowed = False
    with pytest.raises(ArenaFull, match="boss fight"):
        await queue.add_preview(cue={}, duration_ms=1)
    assert queue.empty


# --- Settings ----------------------------------------------------------------------------


async def test_without_a_boss_nothing_is_offered(make_lair: MakeLair):
    lair = make_lair("")
    assert not lair.can("open_boss_fight")
    assert not lair.can("join_boss_fight")
    await lair.trigger("open_boss_fight", ALICE, "r-1")
    assert lair.completed == {"r-1": "canceled"}


async def test_nothing_is_offered_while_there_are_no_cards(tmp_path: Path):
    loaded = feature.load(ConfigStore(tmp_path / "config", environ={}), data_dir=tmp_path)
    ctx = FeatureContext[CardsSettings](loaded, InMemoryBus(), data_dir=tmp_path)
    feature.setup(ctx)
    assert ctx.switched_off == {"cards.open_boss_fight", "cards.join_boss_fight"}
    await ctx.close()


def test_the_reward_ships_with_the_feature(make_lair: MakeLair):
    [reward] = make_lair("").ctx.feature.triggers("join_boss_fight")
    assert isinstance(reward, ChannelPointTrigger)
    assert reward.title == "Join boss fight"


@pytest.mark.parametrize(
    ("config", "problem"),
    [
        ('boss = "demo/longbow"', "settings.boss_fight.boss is 'demo/longbow'"),
        ('boss = "demo/survivor"\nloadout = { hats = [] }', "no slot group 'hats'"),
        ('boss = "demo/survivor"\nloadout = { weapons = ["demo/hat"] }', "'demo/hat'"),
        (
            'boss = "demo/survivor"\nloadout = { traits = ["demo/longbow"] }',
            "can't go into Traits",
        ),
    ],
)
def test_a_wrong_boss_is_refused(make_lair: MakeLair, config: str, problem: str):
    with pytest.raises(ConfigError, match=problem):
        make_lair(f"[settings.boss_fight]\n{config}\n")


def test_a_boss_of_a_disabled_collection_is_a_warning(make_lair: MakeLair):
    assembled = assemble_feature(make_lair('[settings.boss_fight]\nboss = "old/boss"').ctx.feature)
    assert assembled.game is not None
    assert assembled.game.boss_fight.boss is None
    assert any("settings.boss_fight.boss" in warning for warning in assembled.warnings)


def test_unknown_placeholders_are_refused():
    with pytest.raises(ValidationError, match="placeholder"):
        BossFightTexts(won="{hero} wins")


# --- The overlay --------------------------------------------------------------------------


class Screen:
    """The live cue as the overlay gets it."""

    def __init__(self, lair: Lair) -> None:
        self.state: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []
        self.updates = 0
        self.ended = False

        async def on_start(event: LiveCueStarted) -> None:
            assert event.cue == "cards.boss_fight"
            self.state = event.state
            self.ended = False

        async def on_update(event: LiveCueUpdated) -> None:
            self.state = merge_patch(self.state, event.changes)
            self.events += event.events
            self.updates += 1

        async def on_end(event: LiveCueEnded) -> None:
            self.state = merge_patch(self.state, event.changes)
            self.ended = True

        lair.bus.subscribe(LiveCueStarted, on_start)
        lair.bus.subscribe(LiveCueUpdated, on_update)
        lair.bus.subscribe(LiveCueEnded, on_end)

    def names(self) -> list[str]:
        return [fighter["name"] for fighter in self.state["fighters"].values()]


async def test_the_overlay_shows_the_whole_fight(make_lair: MakeLair):
    rifles = ", ".join(['"demo/heirloom_rifle"'] * 3)
    lair = make_lair(CONFIG + f"loadout = {{ weapons = [{rifles}] }}\n")
    screen = Screen(lair)
    await lair.open()
    assert screen.state["phase"] == "sign_up"
    assert screen.state["until"] == 30
    assert screen.state["count"] == "0 / 30 fighters"
    assert "health" not in screen.state["boss"]

    await lair.pass_time(5)
    assert screen.updates == 0, "time alone is no news"
    await lair.join(ALICE)
    assert screen.names() == ["Alice"]
    assert screen.state["time"] == pytest.approx(5)

    await lair.pass_time(25)
    await lair.until(lambda: screen.state["phase"] == "fight")
    alice = screen.state["fighters"]["viewer:1"]
    assert alice["health"] == alice["max_health"] > 0
    assert screen.state["until"] == pytest.approx(screen.state["time"] + 300)
    await lair.join(BOB)
    assert screen.names() == ["Alice", "Bob"]
    assert screen.state["count"] == "2 / 30 fighters"

    await lair.until(lambda: any(e["type"] == "joined" for e in screen.events))
    await lair.until_chat("has defeated", passing=True)
    await lair.until(lambda: screen.ended)
    assert (screen.state["phase"], screen.state["outcome"]) == ("over", "lost")
    assert screen.state["headline"] == "Survivor wins!"
    assert "until" not in screen.state
    assert not any(fighter["alive"] for fighter in screen.state["fighters"].values())
    assert screen.state["boss"]["alive"]

    kinds = [event["type"] for event in screen.events]
    assert kinds.count("died") == 2
    hits = [e for e in screen.events if e["type"] == "attack" and e["by"] == "boss"]
    assert {hit["fighter"] for hit in hits} == {"viewer:1", "viewer:2"}
    times = [event["t"] for event in screen.events]
    assert times == sorted(times)
    assert 30 <= times[0] <= times[-1] <= screen.state["time"]


@pytest.mark.parametrize(
    ("config", "outcome"),
    [
        (CONFIG, "won"),
        (CONFIG.replace("sign_up_seconds", "time_limit = 1\nsign_up_seconds"), "time_up"),
    ],
)
async def test_how_it_ended_is_shown(make_lair: MakeLair, config: str, outcome: str):
    lair = make_lair(config)
    screen = Screen(lair)
    await lair.start(ALICE)
    async with asyncio.timeout(10):
        while not screen.ended:
            await lair.pass_time(0.5)
    assert screen.state["outcome"] == outcome


async def test_nobody_signing_up_is_shown(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    screen = Screen(lair)
    await lair.open()
    await lair.until_chat("Nobody dares", passing=True)
    await lair.until(lambda: screen.ended)
    assert screen.state["outcome"] == "nobody"


async def test_a_failed_fight_is_cancelled_in_the_overlay(
    make_lair: MakeLair, monkeypatch: pytest.MonkeyPatch
):
    def fail(*_: object) -> None:
        raise RuntimeError("broken")

    lair = make_lair(CONFIG)
    screen = Screen(lair)
    await lair.start(ALICE)
    monkeypatch.setattr("tg_feature_cards.domain.combat.engine.Combat.advance", fail)
    await lair.until_chat("is cancelled", passing=True)
    assert screen.ended
    assert screen.state["outcome"] == "cancelled"


async def test_duels_and_the_next_fight_wait_until_the_result_was_shown(make_lair: MakeLair):
    config = CONFIG.replace("outro_ms = 0", "outro_ms = 4000")
    lair = make_lair(config.replace("buffer_ms = 0", "buffer_ms = 500"))
    await lair.start(ALICE)
    await lair.until_chat("Still standing", passing=True)
    await lair.until(lambda: lair.completed == {"alice": "fulfilled"})
    await lair.pass_time(3.5)
    assert not lair.can("open_boss_fight")
    assert not lair.can("duel")
    await lair.pass_time(1.5)
    await lair.until(lambda: lair.can("open_boss_fight") and lair.can("duel"))


async def test_who_drops_out_disappears_from_the_overlay(make_lair: MakeLair):
    lair = make_lair(CONFIG)
    screen = Screen(lair)
    await lair.open()
    await lair.join(ALICE)
    await lair.join(BOB)
    lair.disarm(ALICE)
    await lair.until_chat("Fighters: 1", passing=True)
    await lair.until(lambda: screen.names() == ["Bob"])


def test_overlay_texts_are_checked():
    with pytest.raises(ValidationError, match="unknown or broken placeholder"):
        BossFightOverlayTexts(won="{bos} is dead")
    with pytest.raises(ValidationError, match="unknown or broken placeholder"):
        BossFightOverlayTexts(fighters="{boss}")


# --- What is stored ------------------------------------------------------------------------

BURNING = CONFIG.replace(
    '"demo/pocket_pistol" = 1',
    '"demo/pocket_pistol" = 1, "demo/smoke_bomb" = 1, "demo/resilience" = 1',
)
"""Everybody has two burn traits: one fires when they enter, the other only if they'd die."""


def rows(lair: Lair, query: str) -> list[Any]:
    with closing(sqlite3.connect(lair.db_path)) as db:
        return db.execute(query).fetchall()


def cards_of(lair: Lair, viewer: Viewer) -> set[str]:
    query = f"SELECT card_id FROM inventory WHERE player_id = '{viewer.id}'"
    return {card_id for (card_id,) in rows(lair, query)}


async def test_a_finished_fight_is_stored_and_uses_up_burn_traits(make_lair: MakeLair):
    lair = make_lair(BURNING)
    await lair.start(ALICE)
    await lair.pass_time(1)
    await lair.join(BOB)
    assert rows(lair, "SELECT * FROM boss_fights") == []
    assert "demo/smoke_bomb" in cards_of(lair, ALICE), "used up only at the end"
    await lair.until_chat("Still standing", passing=True)

    [(boss, outcome, duration, left, most)] = rows(
        lair, "SELECT boss, outcome, duration, boss_health, boss_max_health FROM boss_fights"
    )
    assert (boss, outcome, left) == ("demo/survivor", "won", 0)
    assert duration > 1
    assert most > 0
    alice, bob = rows(
        lair,
        "SELECT player_id, character, joined_at, health FROM boss_fighters ORDER BY player_id",
    )
    assert (alice[0], alice[2]) == ("1", 0)
    assert (bob[0], bob[2]) == ("2", pytest.approx(1, abs=0.2))
    assert alice[1] == bob[1] == "demo/gunslinger"
    assert alice[3] > 0
    for viewer in (ALICE, BOB):
        assert cards_of(lair, viewer) == {"demo/pocket_pistol", "demo/resilience"}
    assert rows(lair, "SELECT * FROM loadouts WHERE card_id = 'demo/smoke_bomb'") == []


async def test_a_failed_fight_is_not_stored_and_costs_nothing(
    make_lair: MakeLair, monkeypatch: pytest.MonkeyPatch
):
    def fail(*_: object) -> None:
        raise RuntimeError("broken")

    lair = make_lair(BURNING)
    await lair.start(ALICE, BOB)
    # The very last step fails, when Alice's card is used up already: that is undone.
    use_up = store.consume_cards
    calls: list[str] = []

    def second_fails(db: sqlite3.Connection, player_id: str, card_ids: Sequence[str]) -> None:
        calls.append(player_id)
        if len(calls) == 2:
            fail()
        use_up(db, player_id, card_ids)

    monkeypatch.setattr(store, "consume_cards", second_fails)
    await lair.until_chat("is cancelled", passing=True)
    assert len(calls) == 2
    assert not any("defeated" in text for text in lair.chat)
    assert lair.completed == {"alice": "canceled", "bob": "canceled"}
    assert rows(lair, "SELECT * FROM boss_fights") == []
    assert rows(lair, "SELECT * FROM boss_fighters") == []
    assert "demo/smoke_bomb" in cards_of(lair, ALICE)


# --- Controlled by an admin ----------------------------------------------------------------


@pytest.fixture
def fights(monkeypatch: pytest.MonkeyPatch) -> Callable[[], BossFights]:
    """The ``BossFights`` of the lair made last."""
    made: list[BossFights] = []
    init = BossFights.__init__

    def remember(self: BossFights, *args: Any, **kwargs: Any) -> None:
        init(self, *args, **kwargs)
        made.append(self)

    monkeypatch.setattr(BossFights, "__init__", remember)
    return lambda: made[-1]


type Fights = Callable[[], BossFights]


async def test_an_admin_opens_and_starts_a_fight(make_lair: MakeLair, fights: Fights):
    lair = make_lair(CONFIG)
    control = fights()
    assert (control.status().boss, control.status().phase) == ("Survivor", "none")
    await control.open_now()
    with pytest.raises(BossFightRefused, match="already"):
        await control.open_now()
    assert control.status().phase == "sign_up"
    assert control.status().seconds_left == 30
    with pytest.raises(BossFightRefused, match="Nobody has joined"):
        control.start()

    await lair.join(ALICE)
    [alice] = control.status().fighters
    assert (alice.name, alice.character, alice.health) == ("Alice", "Gunslinger", None)
    control.start()
    await lair.until_chat("begins", passing=True)
    assert lair.clock.time < 2, "it didn't wait for the rest of the sign-up"
    status = control.status()
    assert status.phase == "fight"
    assert status.seconds_left == pytest.approx(300, abs=2)
    assert status.boss_health is not None
    assert status.fighters[0].health == status.fighters[0].max_health
    with pytest.raises(BossFightRefused, match="over already"):
        control.start()
    await lair.until_chat("Still standing", passing=True)
    await lair.until(lambda: control.status().phase == "none")


async def test_a_paused_fight_stands_still(make_lair: MakeLair, fights: Fights):
    lair = make_lair(CONFIG)
    screen = Screen(lair)
    await lair.start(ALICE)
    await lair.pass_time(1)
    await fights().pause()
    before = fights().status()
    assert before.paused
    assert (screen.state["paused"], screen.state["headline"]) == (True, "Paused")
    stopped_at = screen.state["time"]

    await lair.pass_time(400)  # longer than the time limit
    assert fights().status() == before
    await lair.join(BOB)  # joining goes on
    assert [f.name for f in fights().status().fighters] == ["Alice", "Bob"]
    assert screen.state["time"] == stopped_at
    assert all(event["t"] <= stopped_at for event in screen.events), "or it would never be shown"

    await fights().resume()
    assert not screen.state["paused"]
    assert screen.state["headline"] == "Fight!"
    await lair.until_chat("Still standing: Alice, Bob", passing=True)
    [(duration,)] = rows(lair, "SELECT duration FROM boss_fights")
    assert duration < 300


async def test_a_paused_sign_up_waits(make_lair: MakeLair, fights: Fights):
    lair = make_lair(CONFIG)
    await lair.open()
    await lair.join(ALICE)
    await lair.pass_time(10)
    await fights().pause()
    await lair.pass_time(100)
    assert fights().status().phase == "sign_up"
    assert fights().status().seconds_left == pytest.approx(20)
    await fights().resume()
    await lair.pass_time(19)
    assert fights().status().phase == "sign_up"
    await fights().pause()
    fights().start()  # goes on by itself
    assert not fights().status().paused
    await lair.until_chat("begins", passing=True)


@pytest.mark.parametrize("phase", ["sign_up", "fight", "paused"])
async def test_a_cancelled_fight_costs_nothing(make_lair: MakeLair, fights: Fights, phase: str):
    lair = make_lair(BURNING)
    screen = Screen(lair)
    if phase == "sign_up":
        await lair.open()
        await lair.join(ALICE)
    else:
        await lair.start(ALICE)
        await lair.pass_time(1)
    if phase == "paused":
        await fights().pause()
    joining = asyncio.create_task(lair.join(BOB))
    await asyncio.sleep(0)  # still reading Bob's cards

    fights().cancel()
    assert fights().status().phase == "over"
    assert not lair.can("join_boss_fight")
    with pytest.raises(BossFightRefused, match="over already"):
        fights().cancel()
    await lair.until_chat("is cancelled", passing=True)
    await joining
    await lair.until(lambda: lair.completed == {"alice": "canceled", "bob": "canceled"})
    await lair.until(lambda: lair.can("open_boss_fight") and lair.can("duel"))
    assert screen.ended
    assert (screen.state["outcome"], screen.state["paused"]) == ("cancelled", False)
    assert rows(lair, "SELECT * FROM boss_fights") == []
    assert "demo/smoke_bomb" in cards_of(lair, ALICE)
    with pytest.raises(BossFightRefused, match="no boss fight"):
        fights().cancel()


async def test_a_fight_waiting_for_duels_can_be_cancelled(make_lair: MakeLair, fights: Fights):
    lair = make_lair(CONFIG + "[settings.duels.replay]\nintro_ms = 60000")
    await lair.trigger("duel", ALICE)
    await lair.trigger("duel", BOB)
    await lair.open()
    await lair.join(ALICE)
    fights().start()
    await lair.until_chat("starts as soon as", passing=True)
    assert fights().status().phase == "waiting"
    assert fights().status().seconds_left is None
    with pytest.raises(BossFightRefused, match="over already"):
        fights().start()
    fights().cancel()
    await lair.until_chat("is cancelled", passing=True)
    await lair.until(lambda: fights().status().phase == "none")


async def test_without_a_boss_there_is_nothing_to_open(make_lair: MakeLair, fights: Fights):
    make_lair("")
    assert fights().status().boss is None
    with pytest.raises(BossFightRefused, match="No boss is set"):
        await fights().open_now()
