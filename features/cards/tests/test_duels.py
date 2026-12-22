"""Duels: matchmaking rules, storage, the replay data and the chat flow end to end."""

import asyncio
import random
import sqlite3
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest

from tg_contracts import ActionTriggered, Message, PlayCue, SendChatMessage, Viewer
from tg_feature_cards import CardsGame, CardsSettings, feature, store
from tg_feature_cards.chat import CHAT_MESSAGE_LIMIT, fit_chat_message
from tg_feature_cards.domain import Character, Passive, TraitCard, WeaponCard
from tg_feature_cards.domain.combat import Combatant, CombatRules, simulate
from tg_feature_cards.domain.duels import Challenges, Duelist
from tg_feature_cards.duels import target_login
from tg_feature_cards.replay import ReplaySettings, replay_data
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus

ALICE = Viewer(id="1", login="alice", display_name="Alice")
BOB = Viewer(id="2", login="bob", display_name="Bob")
CAROL = Viewer(id="3", login="carol", display_name="Carol")


def duelist(viewer: Viewer) -> Duelist:
    return Duelist(id=viewer.id, name=viewer.display_name)


# --- Matchmaking -------------------------------------------------------------------------


def test_a_named_challenge_can_only_be_accepted_by_its_target():
    book = Challenges(timeout=60, cooldown=0)
    challenge = book.challenge(duelist(ALICE), duelist(BOB), now=0)
    assert book.acceptable_by(CAROL.id, now=1) is None
    assert book.acceptable_by(ALICE.id, now=1) is None
    assert book.acceptable_by(BOB.id, now=1) is challenge


def test_an_open_challenge_can_be_accepted_by_anyone_else():
    book = Challenges(timeout=60, cooldown=0)
    challenge = book.challenge(duelist(ALICE), None, now=0)
    assert book.acceptable_by(ALICE.id, now=1) is None
    assert book.acceptable_by(CAROL.id, now=1) is challenge


def test_named_challenges_come_before_open_ones_and_older_before_newer():
    book = Challenges(timeout=60, cooldown=0)
    book.challenge(duelist(CAROL), None, now=0)
    first = book.challenge(duelist(ALICE), duelist(BOB), now=1)
    book.challenge(Duelist(id="4", name="Dan"), duelist(BOB), now=2)
    assert book.acceptable_by(BOB.id, now=3) is first


def test_challenges_expire():
    book = Challenges(timeout=60, cooldown=0)
    book.challenge(duelist(ALICE), duelist(BOB), now=0)
    assert book.acceptable_by(BOB.id, now=59.9) is not None
    assert book.acceptable_by(BOB.id, now=60) is None
    assert book.pending(now=60) == []


def test_cooldown_and_a_new_challenge_replaces_the_pending_one():
    book = Challenges(timeout=60, cooldown=30)
    book.challenge(duelist(ALICE), duelist(BOB), now=0)
    assert book.cooldown_left(ALICE.id, now=10) == 20
    assert book.cooldown_left(BOB.id, now=10) == 0
    book.challenge(duelist(ALICE), duelist(CAROL), now=31)
    [pending] = book.pending(now=31)
    assert pending.target == duelist(CAROL)


def test_decline_removes_only_challenges_addressed_to_the_player():
    book = Challenges(timeout=60, cooldown=0)
    book.challenge(duelist(ALICE), None, now=0)
    assert book.decline(BOB.id, now=1) is None  # open challenges can't be declined
    book.challenge(duelist(CAROL), duelist(BOB), now=1)
    declined = book.decline(BOB.id, now=2)
    assert declined is not None
    assert declined.challenger == duelist(CAROL)
    assert len(book.pending(now=2)) == 1


def test_nobody_challenges_themselves():
    with pytest.raises(ValueError, match="themselves"):
        Challenges(timeout=60, cooldown=0).challenge(duelist(ALICE), duelist(ALICE), now=0)


@pytest.mark.parametrize(
    ("text", "login"),
    [
        (None, None),
        ("", None),
        ("  ", None),
        ("@Bob", "bob"),
        ("bob trash talk", "bob"),
        ("@", None),
    ],
)
def test_target_login(text: str | None, login: str | None):
    assert target_login(text) == login


# --- Storage -----------------------------------------------------------------------------


@pytest.fixture
def db(tmp_path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(tmp_path / "cards.sqlite3")
    for script in store.MIGRATIONS:
        connection.executescript(script)
    for viewer in (ALICE, BOB, CAROL):
        store.upsert_player(connection, viewer)
    return connection


def record(
    winner: str | None, a: str = ALICE.id, b: str = BOB.id, **fields: Any
) -> store.DuelRecord:
    return store.DuelRecord(
        fought_at="2026-12-20T12:00:00+00:00",
        seed=1,
        player_a=a,
        player_b=b,
        character_a="gunslinger",
        character_b="gunslinger",
        winner=winner,
        duration=5,
        **fields,
    )


def test_player_by_login_ignores_case(db: sqlite3.Connection):
    assert store.player_by_login(db, "BOB") == ("2", "Bob")
    assert store.player_by_login(db, "nobody") is None


def test_used_up_cards_leave_the_inventory_and_the_loadouts(db: sqlite3.Connection):
    store.add_cards(db, ALICE.id, ["resilience", "resilience", "smoke_bomb"])
    for character in ("gunslinger", "sharpshooter"):
        store.replace_loadout(
            db, ALICE.id, character, {"burn_traits": ["resilience", "resilience", "smoke_bomb"]}
        )

    store.record_duel(db, record(None, burned_a=("resilience", "smoke_bomb")))

    assert store.inventory_of(db, ALICE.id) == {"resilience": 1}
    for character in ("gunslinger", "sharpshooter"):
        assert store.loadout_of(db, ALICE.id, character) == {"burn_traits": ["resilience"]}


def test_stats_and_leaderboard_count_wins_losses_and_draws(db: sqlite3.Connection):
    store.record_duel(db, record(ALICE.id))
    store.record_duel(db, record(ALICE.id))
    store.record_duel(db, record(BOB.id))
    store.record_duel(db, record(None))
    store.record_duel(db, record(CAROL.id, a=CAROL.id))

    assert store.duel_stats(db, ALICE.id) == store.DuelStats(
        name="Alice", wins=2, losses=1, draws=1
    )
    assert store.duel_stats(db, BOB.id) == store.DuelStats(name="Bob", wins=1, losses=3, draws=1)
    assert store.duel_stats(db, "nobody") is None
    board = store.leaderboard(db, size=2)
    assert [(s.name, s.wins, s.losses) for s in board] == [("Alice", 2, 1), ("Carol", 1, 0)]


def test_a_player_without_duels_has_zero_stats(db: sqlite3.Connection):
    assert store.duel_stats(db, CAROL.id) == store.DuelStats(name="Carol")
    assert store.leaderboard(db, size=5) == []


# --- Replay ------------------------------------------------------------------------------


def character(**stats: float) -> Character:
    base = {"max_health": 100, "accuracy": 100, "crit_chance": 0, "action_rate": 1.0}
    return Character.model_validate(
        {
            "id": "hero",
            "name": "Hero",
            "rarity": "common",
            "stats": base | stats,
            "slots": [{"id": "s", "name": "S", "amount": 9}],
        }
    )


GUN = WeaponCard.model_validate(
    {
        "id": "gun",
        "name": "Gun",
        "rarity": "common",
        "weapon_type": "rifle",
        "action_type": "single",
        "damage": 40,
        "accuracy": 100,
        "cycle_time": 0,
        "reload_time": 0,
        "max_loaded_ammo": 0,
        "crit_multiplier": 2,
    }
)


def test_replay_times_follow_combat_time_and_speed():
    a = Combatant(name="Alice", character=character(), weapons=(GUN,))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    assert result.duration == 3  # hits at 1, 2, 3

    replay = ReplaySettings(speed=2, intro_ms=500, outro_ms=1000)
    data, duration = replay_data(
        result, (a, b), replay=replay, cards={"gun": GUN}, character_image={"hero": "h.svg"}
    )

    assert duration == 500 + 1500 + 1000
    assert data["end_ms"] == 2000
    assert data["result"] == "Alice wins!"
    fighters: Any = data["fighters"]
    alice, bob = fighters
    assert alice["won"] is True
    assert alice["image"] == "h.svg"
    assert alice["weapons"] == ["Gun"]
    assert bob["health"] == [
        {"at_ms": 1000, "pct": 60.0, "value": 60},
        {"at_ms": 1500, "pct": 20.0, "value": 20},
        {"at_ms": 2000, "pct": 0.0, "value": 0},
    ]
    assert [(p["at_ms"], p["text"], p["kind"], p["lane"]) for p in bob["popups"]] == [
        (1000, "-40", "hit", 0),
        (1500, "-40", "hit", 0),
        (2000, "-40", "hit", 0),
        (2000, "K.O.", "ko", 1),
    ]


def test_max_seconds_speeds_up_long_fights_only():
    assert ReplaySettings(speed=1).ms_per_second(100) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(10) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(40) == 500
    assert ReplaySettings(speed=4, max_seconds=20).ms_per_second(40) == 250


def test_replay_shows_traits_and_draws(demo_game: CardsGame):
    settings = demo_game
    smoke = settings.card_by_id["smoke_bomb"]
    assert isinstance(smoke, TraitCard)
    a = Combatant(name="Alice", character=character(), traits=(smoke,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))

    data, _ = replay_data(
        result, (a, b), replay=ReplaySettings(), cards=settings.card_by_id, character_image={}
    )
    fighters: Any = data["fighters"]
    assert data["result"] == "Draw!"
    assert [(p["text"], p["kind"]) for p in fighters[0]["popups"]] == [("Smoke Bomb", "burn")]
    assert [(p["text"], p["kind"]) for p in fighters[1]["popups"]] == [("Smoke Bomb", "debuff")]


def test_replay_names_the_passive_not_the_card():
    gun = GUN.model_copy(
        update={
            "passive": Passive.model_validate(
                {
                    "name": "Warmed Up",
                    "rules": [
                        {"on": "hit", "effects": [{"type": "modify", "stat": "damage", "add": 1}]}
                    ],
                }
            )
        }
    )
    a = Combatant(name="Alice", character=character(), weapons=(gun,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=1), random.Random(1))
    data, _ = replay_data(
        result, (a, b), replay=ReplaySettings(), cards={"gun": gun}, character_image={}
    )
    fighters: Any = data["fighters"]
    assert [(p["text"], p["kind"]) for p in fighters[0]["popups"]] == [("Warmed Up", "trait")]


def test_replay_shows_a_blocked_hit_without_a_health_change():
    armor = TraitCard.model_validate(
        {
            "id": "armor",
            "name": "Armor",
            "kind": "burn_trait",
            "rarity": "common",
            "rules": [{"on": "incoming_hit", "effects": [{"type": "block"}]}],
        }
    )
    a = Combatant(name="Alice", character=character(), weapons=(GUN,))
    b = Combatant(name="Bob", character=character(), traits=(armor,))
    result = simulate([[a], [b]], CombatRules(time_limit=2), random.Random(1))
    data, _ = replay_data(
        result, (a, b), replay=ReplaySettings(), cards={"armor": armor}, character_image={}
    )
    fighters: Any = data["fighters"]
    popups = [(p["text"], p["kind"]) for p in fighters[1]["popups"]]
    assert popups == [("Armor", "burn"), ("BLOCKED", "saved"), ("-40", "hit")]
    assert [state["value"] for state in fighters[1]["health"]] == [60]


# --- Chat flow, with a real database -----------------------------------------------------

FAST = """
[settings.duels]
cooldown = 30
[settings.duels.replay]
speed = 1000
intro_ms = 0
outro_ms = 0
"""


class Arena:
    def __init__(self, tmp_path: Path, environ: dict[str, str], config: str = FAST) -> None:
        folder = tmp_path / "config" / "features"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "cards.toml").write_text(config, encoding="utf-8")
        loaded = feature.load(
            ConfigStore(tmp_path / "config", environ=environ), data_dir=tmp_path / "data"
        )
        self.bus = InMemoryBus()
        self.ctx = FeatureContext[CardsSettings](loaded, self.bus, data_dir=tmp_path / "data")
        self.db_path = tmp_path / "data" / "cards.sqlite3"
        self.seen: list[Message] = []

        async def remember(message: Message) -> None:
            self.seen.append(message)

        for kind in (PlayCue, SendChatMessage):
            self.bus.subscribe(kind, remember)
        feature.setup(self.ctx)

    async def trigger(
        self, action: str, viewer: Viewer, text: str | None = None, **args: str
    ) -> None:
        event = ActionTriggered(
            action=f"cards.{action}",
            viewer=viewer,
            source="chat_command",
            user_input=text,
            chat_message_id="m",
            args=args,
        )
        await self.ctx.handlers[event.action](event)

    async def armed(self, *viewers: Viewer) -> None:
        for viewer in viewers:
            await self.trigger("open_pack", viewer, pack="demo/armory")
        self.seen.clear()

    def chat(self) -> list[str]:
        return [m.text for m in self.seen if isinstance(m, SendChatMessage)]

    def cues(self) -> list[PlayCue]:
        return [m for m in self.seen if isinstance(m, PlayCue)]

    async def until_chat(self, part: str) -> None:
        for _ in range(200):
            if any(part in text for text in self.chat()):
                return
            await asyncio.sleep(0.01)
        raise AssertionError(f"no chat message with {part!r} in {self.chat()}")

    def rows(self, sql: str) -> list[Any]:
        with sqlite3.connect(self.db_path) as db:
            return db.execute(sql).fetchall()


@pytest.fixture
async def arena(tmp_path: Path, data_dir: Path, environ: dict[str, str]) -> AsyncGenerator[Arena]:
    arena = Arena(tmp_path, environ)
    yield arena
    await arena.ctx.close()


async def test_challenge_accept_fight_replay_and_result(arena: Arena):
    await arena.armed(ALICE, BOB)

    await arena.trigger("duel", ALICE, "@BOB")
    await arena.trigger("accept_duel", BOB)
    await arena.until_chat("defeats")

    challenge, starting, result = arena.chat()
    assert challenge.startswith("⚔️ Alice challenges Bob to a duel!")
    assert starting == "⚔️ Alice vs Bob: the duel begins!"
    [cue] = arena.cues()
    assert cue.cue == "cards.duel"
    assert cue.duration_ms is not None
    assert [f["name"] for f in cue.data["fighters"]] == ["Alice", "Bob"]  # type: ignore[union-attr,index]
    [(a, b, winner)] = arena.rows("SELECT player_a, player_b, winner FROM duels")
    assert (a, b) == ("1", "2")
    winner_name = {"1": "Alice", "2": "Bob"}[winner]
    assert result.startswith(f"🏆 {winner_name} defeats")


async def test_open_challenge_and_stats(arena: Arena):
    await arena.armed(ALICE, CAROL)
    await arena.trigger("duel", ALICE)
    await arena.trigger("accept_duel", CAROL)
    await arena.until_chat("defeats")
    arena.seen.clear()

    await arena.trigger("duel_stats", ALICE)
    await arena.trigger("duel_stats", BOB, "@carol")
    await arena.trigger("duel_leaderboard", BOB)

    alice, carol, board = arena.chat()
    assert alice.startswith("Alice: ")
    assert carol.startswith("Carol: ")
    assert "1 wins" in alice + carol
    assert board.startswith("🏆 Top duelists: 1. ")


def test_long_chat_texts_are_cut_to_twitchs_limit():
    assert fit_chat_message("x" * CHAT_MESSAGE_LIMIT) == "x" * CHAT_MESSAGE_LIMIT
    cut = fit_chat_message("x" * (CHAT_MESSAGE_LIMIT + 1))
    assert len(cut) == CHAT_MESSAGE_LIMIT
    assert cut.endswith("x…")


async def test_refusals(arena: Arena):
    await arena.armed(ALICE)
    await arena.trigger("duel", ALICE, "@nobody")
    await arena.trigger("duel", ALICE, "@alice")
    await arena.trigger("duel", BOB, "@alice")  # Bob has no cards
    await arena.trigger("accept_duel", CAROL)
    await arena.trigger("decline_duel", CAROL)
    await arena.trigger("duel", ALICE)
    await arena.trigger("duel", ALICE)  # cooldown
    await arena.trigger("accept_duel", CAROL)  # Carol has no weapon
    await arena.trigger("duel_leaderboard", ALICE)

    assert arena.chat() == [
        "Alice, nobody hasn't played yet.",
        "Alice, you can't duel yourself.",
        "Bob: Bob needs a weapon equipped to duel.",
        "Carol, there is no challenge for you right now.",
        "Carol, there is no challenge for you right now.",
        "⚔️ Alice is looking for a duel! Type !accept within 60 seconds to fight.",
        "Alice, you can challenge again in 30 seconds.",
        "Carol: Carol needs a weapon equipped to duel.",
        "No duels yet. Challenge someone with !duel!",
    ]
    assert arena.rows("SELECT * FROM duels") == []


async def test_a_challenge_survives_an_accept_without_a_weapon(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.trigger("duel", ALICE)
    await arena.trigger("accept_duel", CAROL)
    assert arena.chat()[-1] == "Carol: Carol needs a weapon equipped to duel."

    await arena.trigger("accept_duel", BOB)
    assert arena.rows("SELECT player_a, player_b FROM duels") == [("1", "2")]


async def test_only_one_of_two_simultaneous_accepts_starts_the_duel(arena: Arena):
    await arena.armed(ALICE, BOB, CAROL)
    await arena.trigger("duel", ALICE)
    await asyncio.gather(arena.trigger("accept_duel", BOB), arena.trigger("accept_duel", CAROL))

    [(challenger, accepter)] = arena.rows("SELECT player_a, player_b FROM duels")
    assert challenger == "1"
    loser = {"2": "Carol", "3": "Bob"}[accepter]
    assert f"{loser}, there is no challenge for you right now." in arena.chat()


async def test_simultaneous_accepts_take_different_open_challenges(arena: Arena):
    dave = Viewer(id="4", login="dave", display_name="Dave")
    await arena.armed(ALICE, BOB, CAROL, dave)
    await arena.trigger("duel", ALICE)
    await arena.trigger("duel", BOB)
    await asyncio.gather(arena.trigger("accept_duel", CAROL), arena.trigger("accept_duel", dave))

    duels = arena.rows("SELECT player_a, player_b FROM duels")
    assert sorted(a for a, _ in duels) == ["1", "2"]
    assert sorted(b for _, b in duels) == ["3", "4"]


async def test_decline(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.trigger("duel", ALICE, "@bob")
    await arena.trigger("decline_duel", BOB)
    await arena.trigger("accept_duel", BOB)
    assert arena.chat()[1:] == [
        "Bob declined Alice's challenge.",
        "Bob, there is no challenge for you right now.",
    ]


async def test_replays_queue_up_and_a_full_arena_refuses(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    slow = FAST.replace("speed = 1000", "speed = 0.001")
    slow = slow.replace("cooldown = 30", "cooldown = 0\nmax_waiting = 1")
    arena = Arena(tmp_path, environ, slow)
    try:
        await arena.armed(ALICE, BOB, CAROL)
        await arena.trigger("duel", ALICE)
        await arena.trigger("accept_duel", BOB)  # plays (for a very long time)
        await arena.until_chat("the duel begins")
        await arena.trigger("duel", ALICE)
        await arena.trigger("accept_duel", CAROL)  # waits
        await arena.trigger("duel", BOB)
        await arena.trigger("accept_duel", CAROL)  # one too many

        assert len(arena.cues()) == 1  # the second replay waits for the first
        assert arena.chat()[-1] == "Carol, the arena is full. Accept again in a moment."
        assert len(arena.rows("SELECT * FROM duels")) == 2
    finally:
        await arena.ctx.close()  # cancels the replay worker
