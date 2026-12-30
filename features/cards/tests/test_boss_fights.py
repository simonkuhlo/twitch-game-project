"""Boss fights: sign-up, joining late, the fight in step with the clock, and the redemptions."""

import asyncio
import random
import sqlite3
import sys
from collections.abc import AsyncGenerator, Callable, Sequence
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import Any, Protocol, cast

import pytest
from pydantic import ValidationError

from tg_contracts import (
    ActionTriggered,
    ChannelPointTrigger,
    CompleteRedemption,
    Message,
    OverlayReported,
    OverlayUpdated,
    SceneChanged,
    SendChatMessage,
    ServiceStateChanged,
    StageChanged,
    Viewer,
)
from tg_feature_cards import CardsSettings, feature, store
from tg_feature_cards.bosses.fight import (
    BossFightRefused,
    BossFights,
    BossSetupRefused,
)
from tg_feature_cards.bosses.settings import BossFightOverlayTexts, BossFightTexts
from tg_feature_cards.bosses.setup import AllyChoice, BossChoice, BossSetup
from tg_feature_cards.bosses.stream import setup_boss_fights
from tg_feature_cards.combat_overlay import replay
from tg_feature_cards.duels.queue import ArenaFull, ReplayQueue
from tg_feature_cards.replies import Replies
from tg_runtime import (
    ConfigError,
    ConfigStore,
    FeatureContext,
    InMemoryBus,
    Stages,
    merge_patch,
    stages_of,
)

ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob", display_name="Bob")
CAROL = Viewer(id="3", login="carol", display_name="Carol")

CONFIG = """
[overlays.combat]
buffer_ms = 0
[settings]
starter_cards = { "demo/pocket_pistol" = 1 }
[settings.boss_fight]
sign_up_seconds = 30
overlay = { outro_ms = 0, fade_ms = 0 }
"""
"""The boss has no weapon, so the viewers win. Every new player has one. The result isn't shown
for any time, so the clock can stand still after the fight."""
SETUP = BossSetup(boss=BossChoice(character="demo/bandit_king"))
ARMED_BOSS = BossSetup(
    boss=BossChoice(character="demo/bandit_king", loadout={"weapons": ["demo/heirloom_rifle"] * 3})
)


def ally(name: str, *weapons: str, character: str = "demo/survivor") -> AllyChoice:
    return AllyChoice(name=name, character=character, loadout={"weapons": list(weapons)})


def with_allies(*allies: AllyChoice, boss: BossChoice = SETUP.boss) -> BossSetup:
    return BossSetup(boss=boss, allies=allies)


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
        # Another feature's overlay is on the same stage.
        self.stages = Stages(self.bus, {**stages_of([loaded]), "other.show": "main"})
        self.ctx = FeatureContext[CardsSettings](
            loaded, self.bus, data_dir=tmp_path / "data", stages=self.stages
        )
        self.db_path = tmp_path / "data" / "cards.sqlite3"
        self.chat: list[str] = []
        self.completed: dict[str, str] = {}
        self.stage = StageChanged(stage="main")

        async def on_stage(message: StageChanged) -> None:
            self.stage = message

        async def on_chat(message: SendChatMessage) -> None:
            self.chat.append(message.text)

        async def on_complete(message: CompleteRedemption) -> None:
            assert message.redemption_id not in self.completed, "completed twice"
            self.completed[message.redemption_id] = message.outcome

        self.bus.subscribe(StageChanged, on_stage)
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

    def cancel_show(self) -> None:
        """As the streamer can on the dashboard."""
        assert self.stage.running is not None
        assert self.stages.cancel("main", self.stage.running.show)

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


class MakeLair(Protocol):
    async def __call__(self, config: str, setup: BossSetup | None = SETUP) -> Lair:
        """``setup``: saved before the start. ``None``: whatever is saved already."""
        ...


@pytest.fixture
async def make_lair(
    tmp_path: Path,
    data_dir: Path,
    environ: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    fights: Fights,
) -> AsyncGenerator[MakeLair]:
    lairs: list[Lair] = []

    async def make(config: str, setup: BossSetup | None = SETUP) -> Lair:
        clock = Clock()
        monkeypatch.setattr(
            sys.modules["tg_feature_cards.feature"],  # the package has a `feature` too
            "setup_boss_fights",
            partial(setup_boss_fights, rng=random.Random(1), now=clock.now, sleep=clock.sleep),
        )
        lair = Lair(tmp_path, environ, config)
        lair.clock = clock
        lairs.append(lair)
        await lair.ctx.start()
        if setup is not None:
            await fights().save_setup(setup)
        return lair

    yield make
    for lair in lairs:
        await lair.ctx.close()


async def test_a_fight_from_sign_up_to_result(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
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
    assert result == "🏆 Bandit King is defeated! Still standing: Alice, Bob."
    await lair.until(lambda: lair.can("open_boss_fight"))
    assert lair.completed == {"opening": "fulfilled", "alice": "fulfilled", "bob": "fulfilled"}
    assert not lair.can("join_boss_fight")


async def test_the_fight_goes_along_with_the_clock(make_lair: MakeLair):
    lair = await make_lair(CONFIG.replace("sign_up_seconds", "time_limit = 5\nsign_up_seconds"))
    await lair.start(ALICE)
    before = len(lair.chat)
    for _ in range(200):  # plenty of steps, but no time
        await asyncio.sleep(0)
    await lair.pass_time(4)
    assert len(lair.chat) == before
    assert await lair.until_chat("Time is up", passing=True) == (
        "⏳ Time is up: Bandit King got away."
    )


async def test_the_boss_can_win(make_lair: MakeLair):
    lair = await make_lair(CONFIG, ARMED_BOSS)
    await lair.start(ALICE)
    text = await lair.until_chat("has defeated", passing=True)
    assert text == "💀 Bandit King has defeated all 1 fighters."
    await lair.until(lambda: lair.completed == {"alice": "fulfilled"})


async def test_joining_late_once(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    await lair.start(ALICE)
    await lair.join(BOB)
    await lair.trigger("join_boss_fight", BOB, "again")
    assert lair.completed == {"again": "canceled"}
    assert lair.chat[-1] == "Bob, you can join a boss fight only once."
    assert "Alice, Bob" in await lair.until_chat("Still standing", passing=True)


async def test_a_full_fight_offers_no_more_places(make_lair: MakeLair):
    lair = await make_lair(CONFIG + "max_fighters = 2\n")
    await lair.open()
    await asyncio.gather(*(lair.join(viewer) for viewer in (ALICE, BOB, CAROL)))
    assert list(lair.completed.values()) == ["canceled"]
    assert lair.chat[-1].endswith("this boss fight is full.")
    assert not lair.can("join_boss_fight")


async def test_nobody_signs_up(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    await lair.open()
    await lair.until_chat("Nobody dares to fight Bandit King.", passing=True)
    await lair.until(lambda: lair.can("open_boss_fight"))
    assert not lair.can("join_boss_fight")


async def test_who_has_no_weapon_does_not_fight(make_lair: MakeLair):
    lair = await make_lair(CONFIG.replace('"demo/pocket_pistol" = 1', ""))
    await lair.open()
    await lair.join(ALICE)
    assert lair.completed == {"alice": "canceled"}
    assert lair.chat[-1] == "Alice, you need a weapon or another action card equipped to fight."


async def test_who_unequips_during_the_sign_up_is_refunded_and_may_come_back(
    make_lair: MakeLair,
):
    lair = await make_lair(CONFIG + "max_fighters = 2\n")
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
    lair = await make_lair(CONFIG)
    await lair.join(ALICE)  # the reward was still visible
    assert lair.completed == {"alice": "canceled"}
    assert lair.chat == ["Alice, there is no boss fight you could join right now."]


async def test_only_one_fight_at_a_time(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    await lair.trigger("open_boss_fight", ALICE, "first")
    await lair.trigger("open_boss_fight", BOB, "second")
    assert lair.completed == {"first": "fulfilled", "second": "canceled"}


@pytest.mark.parametrize("running", [False, True])
async def test_joins_are_refunded_before_twitch_stops(make_lair: MakeLair, running: bool):
    lair = await make_lair(CONFIG)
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

    lair = await make_lair(CONFIG)
    await lair.start(ALICE)
    monkeypatch.setattr("tg_feature_cards.domain.combat.engine.Combat.advance", fail)
    await lair.until_chat("is cancelled", passing=True)
    assert lair.completed == {"alice": "canceled"}
    await lair.until(lambda: lair.can("open_boss_fight"))


async def test_the_fight_does_not_wait_for_twitch(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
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
    lair = await make_lair(CONFIG)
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
    lair = await make_lair(CONFIG)
    await lair.open()
    await lair.until_chat("Nobody dares", passing=True)
    await lair.until(lambda: all(lair.can(action) for action in DUEL_ACTIONS))


async def test_who_asks_for_a_duel_while_the_sign_up_opens_is_refunded(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    asking = asyncio.create_task(lair.trigger("duel", ALICE, "duel"))
    await asyncio.sleep(0)  # still reading Alice's cards
    await lair.open()
    await asking
    assert lair.completed == {"duel": "canceled"}
    assert "Alice, there are no duels during a boss fight." in lair.chat


async def test_the_fight_starts_after_the_last_duel_replay(make_lair: MakeLair):
    lair = await make_lair(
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
    await lair.until_chat("starts as soon as the current show is over")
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
    lair = await make_lair(CONFIG)

    async def fail(*_: object, **__: object) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(replay, "play", fail)
    await lair.trigger("duel", ALICE)
    await lair.trigger("duel", BOB)
    await lair.start(ALICE)


async def test_no_previews_during_a_boss_fight():
    ctx = cast(FeatureContext[CardsSettings], None)  # not used before a replay plays
    queue = ReplayQueue(ctx, Replies(ctx), max_waiting=3)
    queue.previews_allowed = False
    with pytest.raises(ArenaFull, match="boss fight"):
        await queue.add_preview(title="", fight=replay.FightReplay((), 0))
    assert not queue.full


# --- Settings ----------------------------------------------------------------------------


async def test_without_a_boss_nothing_is_offered(make_lair: MakeLair):
    lair = await make_lair("", None)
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


async def test_the_reward_ships_with_the_feature(make_lair: MakeLair):
    lair = await make_lair("", None)
    [reward] = lair.ctx.feature.triggers("join_boss_fight")
    assert isinstance(reward, ChannelPointTrigger)
    assert reward.title == "Join boss fight"


BOSS = "demo/bandit_king"


@pytest.mark.parametrize(
    ("boss", "problem"),
    [
        (BossChoice(character="demo/survivor"), "There is no boss 'demo/survivor'"),
        (BossChoice(character="old/boss"), "There is no boss 'old/boss'"),
        (BossChoice(character=BOSS, loadout={"hats": []}), "no slot group 'hats'"),
        (BossChoice(character=BOSS, loadout={"weapons": ["demo/hat"]}), "'demo/hat'"),
        (
            BossChoice(character=BOSS, loadout={"weapons": ["demo/lucky_charm"]}),
            "can't go into Weapons|no card",
        ),
    ],
)
async def test_a_wrong_setup_is_refused(
    make_lair: MakeLair, fights: Fights, boss: BossChoice, problem: str
):
    lair = await make_lair(CONFIG)
    with pytest.raises(BossSetupRefused, match=problem):
        await fights().save_setup(BossSetup(boss=boss))
    assert fights().setup() == (SETUP, []), "the old one stays"
    assert lair.can("open_boss_fight")


async def test_a_setup_is_kept_and_used_by_the_next_fight(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG, None)
    assert not lair.can("open_boss_fight")
    await fights().save_setup(ARMED_BOSS)
    assert lair.can("open_boss_fight")
    await lair.ctx.close()
    again = await make_lair(CONFIG, None)
    assert fights().setup() == (ARMED_BOSS, [])
    assert again.can("open_boss_fight")


async def test_a_new_setup_does_not_change_a_running_fight(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG)
    await lair.open()
    await lair.join(ALICE)
    await fights().save_setup(ARMED_BOSS.model_copy(update={"allies": (ally("Rex"),)}))
    assert not lair.can("open_boss_fight")
    assert fights().status().allies == []
    assert "Still standing: Alice" in await lair.until_chat("Still standing", passing=True)


@pytest.mark.parametrize(
    ("saved", "said"),
    [
        (SETUP.model_dump_json().replace("bandit_king", "gone"), "There is no boss 'demo/gone'."),
        ('{"boss": 1}', "No boss fight is set up."),
    ],
)
async def test_a_saved_setup_that_no_longer_works(
    make_lair: MakeLair, fights: Fights, saved: str, said: str
):
    first = await make_lair(CONFIG)
    with sqlite3.connect(first.db_path) as db:
        db.execute("UPDATE boss_setup SET setup = ?", (saved,))
    db.close()
    lair = await make_lair(CONFIG, None)
    assert not lair.can("open_boss_fight")
    assert fights().status().boss is None
    with pytest.raises(BossFightRefused, match=said):
        await fights().open_now()


@pytest.mark.parametrize("moved", ['boss = "demo/survivor"', "loadout = { weapons = [] }"])
async def test_the_old_settings_say_where_they_went(make_lair: MakeLair, moved: str):
    with pytest.raises(ConfigError, match="Boss fight page"):
        await make_lair(f"[settings.boss_fight]\n{moved}\n")


# --- Allies ------------------------------------------------------------------------------


async def test_allies_fight_along(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG, with_allies(ally("Rex", "demo/heirloom_rifle")))
    screen = Screen(lair)
    await lair.open()
    assert [(ally["label"], ally["name"]) for ally in screen.role("ally")] == [("Ally", "Rex")]
    assert screen.state["count"] == "0 / 30 fighters"
    await lair.join(ALICE)
    assert [f.name for f in fights().status().fighters] == ["Alice"]
    assert [f.name for f in fights().status().allies] == ["Rex"]
    text = await lair.until_chat("Still standing", passing=True)
    assert text.endswith("Still standing: Alice.")
    await lair.until(lambda: screen.ended)
    rex = screen.state["fighters"]["fighter:ally:1"]
    assert rex["name"] == "Rex"
    assert rex["health"] > 0
    assert screen.names() == ["Alice"]
    assert "fighter:ally:1" in {e["by"] for e in screen.events if e["type"] == "attack"}
    assert rows(lair, "SELECT player_id FROM boss_fighters") == [("1",)]
    assert rows(lair, "SELECT id FROM players") == [("1",)]


async def test_allies_alone_do_not_fight(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG, with_allies(ally("Rex")))
    await lair.open()
    with pytest.raises(BossFightRefused, match="Nobody has joined"):
        fights().start()
    await lair.until_chat("Nobody dares", passing=True)


async def test_allies_take_no_place(make_lair: MakeLair):
    config = CONFIG.replace("sign_up_seconds", "max_fighters = 1\nsign_up_seconds")
    lair = await make_lair(config, with_allies(ally("Rex")))
    await lair.start(ALICE)
    await lair.join(BOB)
    assert lair.completed == {"bob": "canceled"}


async def test_the_fight_is_lost_without_viewers(make_lair: MakeLair):
    """However many allies are left."""
    allies = [ally(name, character=BOSS) for name in ("Rex", "Fido", "Bello")]
    lair = await make_lair(CONFIG, with_allies(*allies, boss=ARMED_BOSS.boss))
    screen = Screen(lair)
    await lair.start(ALICE)
    text = await lair.until_chat("has defeated", passing=True)
    assert text == "💀 Bandit King has defeated all 1 fighters."
    await lair.until(lambda: screen.ended)
    assert screen.state["outcome"] == "lost"
    assert any(shown["alive"] for shown in screen.role("ally"))


async def test_too_many_allies_are_refused(make_lair: MakeLair, fights: Fights):
    await make_lair(CONFIG.replace("sign_up_seconds", "max_allies = 1\nsign_up_seconds"))
    with pytest.raises(BossSetupRefused, match="at most 1"):
        await fights().save_setup(with_allies(ally("Rex"), ally("Fido")))
    with pytest.raises(BossSetupRefused, match="Rex: There is no character"):
        await fights().save_setup(with_allies(ally("Rex", character="demo/longbow")))


def test_unknown_placeholders_are_refused():
    with pytest.raises(ValidationError, match="placeholder"):
        BossFightTexts(won="{hero} wins")


# --- The overlay --------------------------------------------------------------------------


class Screen:
    """What the combat overlay gets."""

    def __init__(self, lair: Lair) -> None:
        self.state: dict[str, Any] = {}
        """Stays when the fight has left."""
        self.events: list[dict[str, Any]] = []
        self.updates = 0
        self.shown = False
        self.ended = False

        async def on_reported(event: OverlayReported) -> None:
            assert event.overlay == "cards.combat"
            self.ended = self.shown and not event.state
            self.shown = bool(event.state)
            self.state = event.state or self.state

        async def on_update(event: OverlayUpdated) -> None:
            self.state = merge_patch(self.state, event.changes)
            self.events += event.events
            self.updates += 1

        lair.bus.subscribe(OverlayReported, on_reported)
        lair.bus.subscribe(OverlayUpdated, on_update)

    def role(self, role: str) -> list[dict[str, Any]]:
        fighters: list[dict[str, Any]] = list(self.state["fighters"].values())
        return [fighter for fighter in fighters if fighter["role"] == role]

    @property
    def boss(self) -> dict[str, Any]:
        [boss] = self.role("boss")
        return boss

    def names(self) -> list[str]:
        return [fighter["name"] for fighter in self.role("fighter")]


BOSS_KEY = "fighter:boss:demo/bandit_king"


async def test_the_overlay_shows_the_whole_fight(make_lair: MakeLair):
    lair = await make_lair(CONFIG, ARMED_BOSS)
    screen = Screen(lair)
    await lair.open()
    assert screen.state["phase"] == "sign_up"
    assert screen.state["until"] == 30
    assert screen.state["count"] == "0 / 30 fighters"
    assert "health" not in screen.boss
    assert screen.state["view"] == "boss_fight"

    await lair.pass_time(5)
    assert screen.updates == 0, "time alone is no news"
    await lair.join(ALICE)
    assert screen.names() == ["Alice"]
    assert screen.state["time"] == pytest.approx(5)

    await lair.pass_time(25)
    await lair.until(lambda: screen.state["phase"] == "fight")
    alice = screen.state["fighters"]["fighter:1"]
    assert alice["health"] == alice["max_health"] > 0
    assert screen.state["until"] == pytest.approx(screen.state["time"] + 300)
    await lair.join(BOB)
    assert screen.names() == ["Alice", "Bob"]
    assert screen.state["count"] == "2 / 30 fighters"

    await lair.until(lambda: any(e["type"] == "joined" for e in screen.events))
    await lair.until_chat("has defeated", passing=True)
    await lair.until(lambda: screen.ended)
    assert (screen.state["phase"], screen.state["outcome"]) == ("over", "lost")
    assert screen.state["headline"] == "Bandit King wins!"
    assert "until" not in screen.state
    assert not any(fighter["alive"] for fighter in screen.role("fighter"))
    assert screen.boss["alive"]

    kinds = [event["type"] for event in screen.events]
    assert kinds.count("died") == 2
    hits = [e for e in screen.events if e["type"] == "attack" and e["by"] == BOSS_KEY]
    assert {hit["fighter"] for hit in hits} == {"fighter:1", "fighter:2"}
    times = [event["t"] for event in screen.events]
    assert times == sorted(times)
    assert 30 <= times[0] <= times[-1] <= screen.state["time"]


CURSE = """
[[cards]]
id = "curse"
name = "Curse"
kind = "action"
rarity = "common"
cycle_time = 1
max_uses = 1
effects = [{ type = "modify", stat = "max_health", multiply = 0.5, target = "enemies" }]
"""


async def test_the_overlay_shows_health_that_drops_with_the_max_health(
    make_lair: MakeLair, data_dir: Path
):
    collection = data_dir / "cards" / "collections" / "demo" / "collection.toml"
    with collection.open("a", encoding="utf-8") as file:
        file.write(CURSE)
    lair = await make_lair(CONFIG, with_allies(ally("Rex", "demo/curse")))
    screen = Screen(lair)
    await lair.start(ALICE)
    await lair.pass_time(5)
    await lair.until(lambda: any(e["type"] == "capped" for e in screen.events))
    [capped] = [e for e in screen.events if e["type"] == "capped"]
    boss = screen.boss
    assert capped["fighter"] == BOSS_KEY
    assert boss["health"] <= boss["max_health"] == capped["health"]


@pytest.mark.parametrize(
    ("config", "outcome"),
    [
        (CONFIG, "won"),
        (CONFIG.replace("sign_up_seconds", "time_limit = 1\nsign_up_seconds"), "time_up"),
    ],
)
async def test_how_it_ended_is_shown(make_lair: MakeLair, config: str, outcome: str):
    lair = await make_lair(config)
    screen = Screen(lair)
    await lair.start(ALICE)
    async with asyncio.timeout(10):
        while not screen.ended:
            await lair.pass_time(0.5)
    assert screen.state["outcome"] == outcome


async def test_nobody_signing_up_is_shown(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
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

    lair = await make_lair(CONFIG)
    screen = Screen(lair)
    await lair.start(ALICE)
    monkeypatch.setattr("tg_feature_cards.domain.combat.engine.Combat.advance", fail)
    await lair.until_chat("is cancelled", passing=True)
    await lair.until(lambda: screen.ended)
    assert screen.state["outcome"] == "cancelled"


async def test_duels_and_the_next_fight_wait_until_the_result_was_shown(make_lair: MakeLair):
    config = CONFIG.replace("outro_ms = 0", "outro_ms = 4000")
    lair = await make_lair(config.replace("buffer_ms = 0", "buffer_ms = 500"))
    await lair.start(ALICE)
    await lair.until_chat("Still standing", passing=True)
    await lair.until(lambda: lair.completed == {"alice": "fulfilled"})
    await lair.pass_time(3.5)
    assert not lair.can("open_boss_fight")
    assert not lair.can("duel")
    await lair.pass_time(1.5)
    await lair.until(lambda: lair.can("open_boss_fight") and lair.can("duel"))


async def test_who_drops_out_disappears_from_the_overlay(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    screen = Screen(lair)
    await lair.open()
    await lair.join(ALICE)
    await lair.join(BOB)
    lair.disarm(ALICE)
    await lair.until_chat("Fighters: 1", passing=True)
    await lair.until(lambda: screen.names() == ["Bob"])


async def test_the_fight_waits_for_the_show_of_another_feature(make_lair: MakeLair):
    lair = await make_lair(CONFIG)
    screen = Screen(lair)
    async with lair.stages.book("other.show", "A big show"):
        await lair.open()
        await lair.join(ALICE)  # signing up doesn't need the stage
        await lair.pass_time(30)
        await lair.until_chat("starts as soon as the current show is over")
        await lair.join(BOB)
        await lair.pass_time(10)
        assert not screen.shown
        assert [show.title for show in lair.stage.waiting] == ["Boss fight: Bandit King"]
    await lair.until(lambda: screen.shown)
    assert screen.names() == ["Alice", "Bob"], "the state alone shows what happened before"
    await lair.until_chat("Fighters: 2", passing=True)
    await lair.until(lambda: screen.state["phase"] == "fight")


async def test_a_sign_up_that_nobody_sees_can_be_cancelled(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG)
    screen = Screen(lair)
    async with lair.stages.book("other.show", "A big show"):
        await lair.open()
        await lair.join(ALICE)
        fights().cancel()
        await lair.until_chat("is cancelled", passing=True)
        await lair.until(lambda: lair.can("open_boss_fight"))
        await lair.until(lambda: not lair.stage.waiting)
    assert lair.completed == {"alice": "canceled"}
    assert not screen.state


@pytest.mark.parametrize("running", [False, True])
async def test_cancelling_the_show_cancels_the_fight(make_lair: MakeLair, running: bool):
    lair = await make_lair(CONFIG)
    screen = Screen(lair)
    if running:
        await lair.start(ALICE)
    else:
        await lair.open()
        await lair.join(ALICE)
    await lair.until(lambda: screen.shown)
    lair.cancel_show()
    await lair.until(lambda: screen.ended)
    await lair.until_chat("is cancelled", passing=True)
    await lair.until(lambda: lair.can("open_boss_fight") and lair.can("duel"))
    assert lair.completed == {"alice": "canceled"}
    assert rows(lair, "SELECT * FROM boss_fights") == []
    await lair.until(lambda: lair.stage.running is None)


async def test_cancelling_the_show_of_the_result_changes_nothing(make_lair: MakeLair):
    lair = await make_lair(CONFIG.replace("outro_ms = 0", "outro_ms = 60000"))
    screen = Screen(lair)
    await lair.start(ALICE)
    await lair.until_chat("Still standing", passing=True)
    await lair.until(lambda: lair.completed == {"alice": "fulfilled"})
    lair.cancel_show()
    await lair.until(lambda: screen.ended and lair.can("open_boss_fight"))
    assert not any("is cancelled" in text for text in lair.chat)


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
"""Everybody has two consumables: one fires when they enter, the other only if they'd die."""


def rows(lair: Lair, query: str) -> list[Any]:
    with closing(sqlite3.connect(lair.db_path)) as db:
        return db.execute(query).fetchall()


def cards_of(lair: Lair, viewer: Viewer) -> set[str]:
    query = f"SELECT card_id FROM inventory WHERE player_id = '{viewer.id}'"
    return {card_id for (card_id,) in rows(lair, query)}


async def test_a_finished_fight_is_stored_and_uses_up_consumables(make_lair: MakeLair):
    lair = await make_lair(BURNING)
    await lair.start(ALICE)
    await lair.pass_time(1)
    await lair.join(BOB)
    assert rows(lair, "SELECT * FROM boss_fights") == []
    assert "demo/smoke_bomb" in cards_of(lair, ALICE), "used up only at the end"
    await lair.until_chat("Still standing", passing=True)

    [(boss, outcome, duration, left, most)] = rows(
        lair, "SELECT boss, outcome, duration, boss_health, boss_max_health FROM boss_fights"
    )
    assert (boss, outcome, left) == ("demo/bandit_king", "won", 0)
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

    lair = await make_lair(BURNING)
    await lair.start(ALICE, BOB)
    # The very last step fails, when Alice's card is used up already: that is undone.
    use_up = store.consume_cards
    calls: list[str] = []

    def second_fails(db: sqlite3.Connection, player_id: str, card_ids: Sequence[str]) -> None:
        calls.append(player_id)
        if len(calls) == 2:
            fail()
        use_up(db, player_id, card_ids)

    monkeypatch.setattr("tg_feature_cards.store.boss_fights.consume_cards", second_fails)
    await lair.until_chat("is cancelled", passing=True)
    assert len(calls) == 2
    assert not any("defeated" in text for text in lair.chat)
    assert lair.completed == {"alice": "canceled", "bob": "canceled"}
    assert rows(lair, "SELECT * FROM boss_fights") == []
    assert rows(lair, "SELECT * FROM boss_fighters") == []
    assert "demo/smoke_bomb" in cards_of(lair, ALICE)


# --- Controlled by an admin ----------------------------------------------------------------


async def test_an_admin_opens_and_starts_a_fight(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG)
    control = fights()
    assert (control.status().boss, control.status().phase) == ("Bandit King", "none")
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
    lair = await make_lair(CONFIG)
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
    lair = await make_lair(CONFIG)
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
    lair = await make_lair(BURNING)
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
    lair = await make_lair(CONFIG + "[settings.duels.replay]\nintro_ms = 60000")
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
    await make_lair("", None)
    assert fights().status().boss is None
    with pytest.raises(BossFightRefused, match="No boss fight is set up"):
        await fights().open_now()


# --- Following the scene -------------------------------------------------------------------


def following(next_fight: str = "on_entry", more: str = "") -> str:
    """A config with the boss scenes *Lair* and *Cave*, and a break of 100 seconds."""
    return (
        CONFIG + f"[settings.boss_fight.scenes]\nnames = ['Lair', 'Cave']\n"
        f"next_fight = '{next_fight}'\nbreak_seconds = 100\n{more}"
    )


async def switch(lair: Lair, scene: str) -> None:
    await lair.bus.publish(SceneChanged(scene=scene))
    await lair.pass_time(0.3)


async def fight_in_scene(lair: Lair, fights: Fights) -> None:
    """The fight that is open is fought until the next one is possible."""
    await lair.join(ALICE)
    await lair.until_chat("Still standing", passing=True)
    async with asyncio.timeout(10):
        while fights().status().phase in ("fight", "over"):
            await lair.pass_time(0.1)
    lair.chat.clear()


async def test_a_scene_opens_pauses_and_continues_a_fight(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following())
    await switch(lair, "Chatting")
    assert fights().status().phase == "none"
    await switch(lair, "Lair")
    assert fights().status().phase == "sign_up"
    await lair.join(ALICE)

    await switch(lair, "Chatting")
    before = fights().status()
    assert (before.paused, before.auto_paused) == (True, True)
    await lair.pass_time(1000)
    assert fights().status() == before, "it stays paused by default"
    await switch(lair, "Cave")
    assert not fights().status().paused
    await lair.until_chat("begins", passing=True)

    await switch(lair, "Chatting")
    assert (fights().status().phase, fights().status().paused) == ("fight", True)
    await switch(lair, "Lair")
    await lair.until_chat("Still standing", passing=True)


async def test_only_entering_a_boss_scene_counts(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following())
    await switch(lair, "Lair")
    await fight_in_scene(lair, fights)
    await switch(lair, "Lair")  # OBS has reconnected
    await switch(lair, "Cave")
    await lair.pass_time(500)
    assert fights().status().phase == "none"
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    assert fights().status().phase == "sign_up", "no break is needed"


async def test_without_scenes_nothing_follows(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(CONFIG)
    await switch(lair, "Lair")
    assert fights().status().phase == "none"
    await lair.open()
    await switch(lair, "Chatting")
    assert not fights().status().paused


async def test_an_admin_wins_over_the_scene(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following(more="cancel_after_seconds = 50"))
    await switch(lair, "Lair")
    await fights().pause()
    await switch(lair, "Chatting")
    await lair.pass_time(60)
    assert fights().status().phase == "sign_up", "only a pause by the scene ends by itself"
    await switch(lair, "Lair")
    assert fights().status().paused

    await fights().resume()
    await switch(lair, "Chatting")
    await fights().pause()  # takes the pause over
    await switch(lair, "Lair")
    assert fights().status().paused

    await fights().resume()
    await switch(lair, "Chatting")
    await fights().resume()
    await lair.pass_time(5)
    assert not fights().status().paused, "it may go on in another scene"


async def test_a_break_between_visits(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following("on_entry_after_break"))
    await switch(lair, "Lair")
    await fight_in_scene(lair, fights)
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    await lair.pass_time(150)
    assert fights().status().phase == "none", "not in this visit"
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    assert fights().status().phase == "sign_up"


async def test_fights_repeat_while_the_scene_stays(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following("repeat"))
    await switch(lair, "Lair")
    await fight_in_scene(lair, fights)
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    await lair.pass_time(90)
    assert fights().status().phase == "none", "coming back doesn't skip the break"
    await lair.pass_time(15)
    assert fights().status().phase == "sign_up"

    await fight_in_scene(lair, fights)
    await switch(lair, "Chatting")
    await lair.pass_time(150)
    assert fights().status().phase == "none", "only in a boss scene"


async def test_cancelling_ends_the_repetition(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following("repeat"))
    await switch(lair, "Lair")
    fights().cancel()
    await lair.pass_time(200)
    assert fights().status().phase == "none"
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    assert fights().status().phase == "sign_up"


@pytest.mark.parametrize("back", [False, True])
async def test_who_stays_away_too_long_cancels_the_fight(
    make_lair: MakeLair, fights: Fights, back: bool
):
    lair = await make_lair(following(more="cancel_after_seconds = 50"))
    await switch(lair, "Lair")
    await lair.join(ALICE)
    await switch(lair, "Chatting")
    await lair.pass_time(40)
    if back:  # the time starts anew
        await switch(lair, "Lair")
        await switch(lair, "Chatting")
        await lair.pass_time(40)
        assert fights().status().auto_paused
    await lair.pass_time(15)
    assert lair.completed == {"alice": "canceled"}
    assert fights().status().phase == "none"
    assert lair.can("duel")
    await switch(lair, "Lair")
    assert fights().status().phase == "sign_up"


async def test_coming_back_while_the_result_is_shown(make_lair: MakeLair, fights: Fights):
    lair = await make_lair(following().replace("outro_ms = 0", "outro_ms = 5000"))
    await switch(lair, "Lair")
    await lair.join(ALICE)
    await lair.until_chat("Still standing", passing=True)
    await switch(lair, "Chatting")
    await switch(lair, "Lair")
    assert fights().status().phase == "over"
    await lair.pass_time(6)
    assert fights().status().phase == "sign_up"


async def test_a_scene_without_a_setup_only_warns(
    make_lair: MakeLair, fights: Fights, caplog: pytest.LogCaptureFixture
):
    lair = await make_lair(following(), None)
    await switch(lair, "Lair")
    assert fights().status().phase == "none"
    assert "No boss fight is set up" in caplog.text
