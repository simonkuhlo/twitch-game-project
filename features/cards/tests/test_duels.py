"""Duels: matchmaking rules, storage, the replay data and the chat flow end to end."""

import asyncio
import random
import sqlite3
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest

from tg_contracts import (
    ActionTriggered,
    ChannelPointTrigger,
    CompleteRedemption,
    Message,
    PlayCue,
    SendChatMessage,
    ServiceStateChanged,
    StageChanged,
    StopCue,
    Viewer,
)
from tg_feature_cards import CardsGame, CardsSettings, feature, store
from tg_feature_cards.chat import CHAT_MESSAGE_LIMIT, fit_chat_message
from tg_feature_cards.domain import Character, Passive, RuleCard, WeaponCard
from tg_feature_cards.domain.combat import Combatant, CombatResult, CombatRules, simulate
from tg_feature_cards.domain.duels import Challenges, Duelist
from tg_feature_cards.duels.chat import target_login
from tg_feature_cards.duels.replay import ReplaySettings, replay_data
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus, Stages, stages_of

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


def test_who_is_matched_with_whom():
    book = Challenges(timeout=60, cooldown=0)
    open_ = book.challenge(duelist(ALICE), None, now=0)
    named = book.challenge(duelist(BOB), duelist(CAROL), now=1)
    # Those who want exactly this player come first; nobody is matched with themselves.
    assert book.matching(CAROL.id, None, now=2) == [named, open_]
    assert book.matching(ALICE.id, None, now=2) == []
    # Who names somebody only gets them, and only if they want this player or anyone.
    assert book.matching(CAROL.id, ALICE.id, now=2) == [open_]
    assert book.matching(CAROL.id, BOB.id, now=2) == [named]
    assert book.matching(ALICE.id, BOB.id, now=2) == []


def test_withdraw_takes_out_the_players_own_challenge():
    book = Challenges(timeout=60, cooldown=0)
    challenge = book.challenge(duelist(ALICE), duelist(BOB), now=0)
    assert book.withdraw(BOB.id, now=1) is None
    assert book.withdraw(ALICE.id, now=1) is challenge
    assert book.pending(now=1) == []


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
            db, ALICE.id, character, {"consumables": ["resilience", "resilience", "smoke_bomb"]}
        )

    store.record_duel(db, record(None, burned_a=("resilience", "smoke_bomb")))

    assert store.inventory_of(db, ALICE.id) == {"resilience": 1}
    for character in ("gunslinger", "sharpshooter"):
        assert store.loadout_of(db, ALICE.id, character) == {"consumables": ["resilience"]}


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
        "fire_mode": "single",
        "damage": 40,
        "accuracy": 100,
        "cycle_time": 0,
        "reload_time": 0,
        "max_loaded_ammo": 0,
        "crit_multiplier": 2,
    }
)


def data_of(
    result: CombatResult, *fighters: Combatant, replay: ReplaySettings | None = None
) -> tuple[Any, int]:
    return replay_data(
        result,
        fighters,
        replay=replay or ReplaySettings(),
        image_of=lambda card: f"{card.id}.svg",
        color_of=lambda card: "#123456",
    )


def times(states: list[dict[str, Any]], *keys: str) -> list[tuple[Any, ...]]:
    return [tuple(state[key] for key in ("at_ms", *keys)) for state in states]


def test_replay_times_follow_combat_time_and_speed():
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    assert result.duration == 3  # hits at 1, 2, 3

    replay = ReplaySettings(speed=2, intro_ms=500, outro_ms=1000)
    data, duration = data_of(result, a, b, replay=replay)

    assert duration == 500 + 1500 + 1000
    assert data["end_ms"] == 2000
    assert data["result"] == "Alice wins!"
    alice, bob = data["fighters"]
    assert (alice["won"], alice["died"]) == (True, False)
    assert (bob["won"], bob["died"], bob["died_ms"]) == (False, True, 2000)
    assert alice["image"] == "hero.svg"
    assert [(w["name"], w["image"], w["color"]) for w in alice["action_cards"]] == [
        ("Gun", "gun.svg", "#123456")
    ]
    assert bob["health"] == [
        {"at_ms": 1000, "pct": 60.0, "value": 60},
        {"at_ms": 1500, "pct": 20.0, "value": 20},
        {"at_ms": 2000, "pct": 0.0, "value": 0},
    ]
    assert times(bob["numbers"], "text", "crit") == [
        (1000, "-40", False),
        (1500, "-40", False),
        (2000, "-40", False),
    ]
    assert times(data["attacks"], "outcome", "weapon_type", "side") == [
        (1000, "hit", "rifle", 0),
        (1500, "hit", "rifle", 0),
        (2000, "hit", "rifle", 0),
    ]


def test_replay_shows_healing_and_damage_without_an_attack():
    card = RuleCard.model_validate(
        {
            "id": "brawler",
            "name": "Brawler",
            "kind": "passive",
            "rarity": "common",
            "rules": [
                {
                    "on": "damage_taken",
                    "effects": [
                        {"type": "heal", "amount": 15},
                        {"type": "damage", "amount": 7, "target": "enemies"},
                    ],
                }
            ],
        }
    )
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character(), passives=(card,))
    result = simulate([[a], [b]], CombatRules(time_limit=1.5), random.Random(1))
    data, _ = data_of(result, a, b, replay=ReplaySettings(intro_ms=0))
    alice, bob = data["fighters"]
    assert times(bob["numbers"], "text", "heal") == [(1000, "-40", False), (1000, "+15", True)]
    assert times(bob["health"], "value") == [(1000, 60), (1000, 75)]
    assert times(alice["numbers"], "text", "heal") == [(1000, "-7", False)]
    assert times(alice["health"], "value") == [(1000, 93)]


def test_replay_shows_health_that_drops_with_the_max_health():
    curse = {"type": "modify", "stat": "max_health", "add": -30, "target": "enemies"}
    rules = [{"on": "before_attack", "effects": [curse], "max_fires": 1}]
    card = RuleCard.model_validate(
        {"id": "curse", "name": "Curse", "kind": "passive", "rarity": "common", "rules": rules}
    )
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,), passives=(card,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=1.2), random.Random(1))
    data, _ = data_of(result, a, b, replay=ReplaySettings(intro_ms=0))
    bob = data["fighters"][1]
    assert times(bob["health"], "value") == [(1000, 70), (1000, 30)]
    assert times(bob["numbers"], "text") == [(1000, "-40")], "only the hit has a number"
    assert bob["effects"] == []


def test_max_seconds_speeds_up_long_fights_only():
    assert ReplaySettings(speed=1).ms_per_second(100) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(10) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(40) == 500
    assert ReplaySettings(speed=4, max_seconds=20).ms_per_second(40) == 250


def test_replay_flashes_used_passives_and_shows_draws(demo_game: CardsGame):
    smoke = demo_game.card_by_id["smoke_bomb"]
    assert isinstance(smoke, RuleCard)
    a = Combatant(name="Alice", character=character(), passives=(smoke, smoke))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))

    data, _ = data_of(result, a, b)
    alice, bob = data["fighters"]
    assert data["result"] == "Draw!"
    # Two at the same moment are shown next to each other.
    assert times(alice["flashes"], "label", "lane") == [
        (1500, "Smoke Bomb", 1),
        (1500, "Smoke Bomb", 2),
    ]
    assert [times(card["burned"]) for card in alice["passives"]] == [[(1500,)], [(1500,)]]
    assert bob["flashes"] == []


def test_a_winning_team_is_named_together():
    team = [Combatant(name=n, character=character(), action_cards=(GUN,)) for n in ("Ann", "Ben")]
    boss = Combatant(name="Boss", character=character())
    result = simulate([team, [boss]], CombatRules(), random.Random(1))
    assert data_of(result, *team, boss)[0]["result"] == "Ann, Ben win!"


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
    a = Combatant(name="Alice", character=character(), action_cards=(gun,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=1), random.Random(1))
    data, _ = data_of(result, a, b)
    assert sorted(times(data["fighters"][0]["flashes"], "lane", "label")) == [
        (2500, 0, "Gun"),
        (2500, 1, "Warmed Up"),
    ]


def test_replay_shows_a_blocked_hit_without_a_health_change():
    armor = RuleCard.model_validate(
        {
            "id": "armor",
            "name": "Armor",
            "kind": "consumable",
            "rarity": "common",
            "rules": [{"on": "incoming_hit", "effects": [{"type": "block"}]}],
        }
    )
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character(), passives=(armor,))
    result = simulate([[a], [b]], CombatRules(time_limit=2), random.Random(1))
    data, _ = data_of(result, a, b)
    bob = data["fighters"][1]
    assert [attack["outcome"] for attack in data["attacks"]] == ["blocked", "hit"]
    assert times(bob["effects"], "effect") == [(2500, "blocked")]
    assert times(bob["numbers"], "text") == [(3500, "-40")]
    assert [state["value"] for state in bob["health"]] == [60]


def slow_gun(**change: float) -> WeaponCard:
    return GUN.model_copy(update={"damage": 1, **change})


def test_replay_shows_the_progress_of_actions_and_weapons():
    gun = slow_gun(cycle_time=1.5, max_loaded_ammo=2, reload_time=4)
    a = Combatant(name="Alice", character=character(), action_cards=(gun,))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))
    data, _ = data_of(result, a, b, replay=ReplaySettings(intro_ms=0))
    alice, bob = data["fighters"]
    [weapon] = alice["action_cards"]

    assert times(alice["waits"], "dur_ms", "fill", "pace", "busy")[:2] == [
        (0, 1000, 1, "usual", False),
        (1000, 1000, 1, "usual", False),
    ]
    assert times(alice["actions"], "action")[:4] == [
        (1000, "attack"),
        (2000, "idle"),  # still cycling
        (3000, "attack"),
        (4000, "idle"),  # reloading
    ]
    assert times(weapon["cycling"], "dur_ms", "fill") == [(1000, 1500, 1)]
    # The fight ends during these two, so they stop on the way.
    assert times(weapon["reloading"], "dur_ms", "fill") == [(3000, 2000, 0.5)]
    assert times(bob["waits"], "dur_ms", "fill") == [(0, 5000, 0.5)]


@pytest.mark.parametrize(
    ("speed", "busy_below_ms", "busy"),
    [
        (1, 500, True),  # each wait takes 400 ms
        (1, 400, False),
        (1, 0, False),
        (0.5, 500, False),  # the viewer sees 800 ms
        (2, 300, True),
    ],
)
def test_progress_too_fast_to_follow_becomes_one_busy_stretch(
    speed: float, busy_below_ms: int, busy: bool
):
    a = Combatant(name="Alice", character=character(action_rate=0.4), action_cards=(slow_gun(),))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(time_limit=4), random.Random(1))
    replay = ReplaySettings(intro_ms=0, speed=speed, busy_below_ms=busy_below_ms)
    alice = data_of(result, a, b, replay=replay)[0]["fighters"][0]

    assert [wait["busy"] for wait in alice["waits"]] == ([True] if busy else [False] * 10)
    if busy:
        assert alice["waits"][0]["dur_ms"] == round(4000 / speed)
        assert all(blink["at_ms"] >= 4000 / speed for blink in alice["actions"]), "stays calm"


def test_what_faster_than_usual_compares_with_is_a_setting():
    quick = RuleCard.model_validate(
        {
            "id": "quick",
            "name": "Quick",
            "kind": "passive",
            "rarity": "common",
            "rules": [
                {
                    "on": "combat_start",
                    "effects": [{"type": "modify", "stat": "action_rate", "multiply": 0.5}],
                }
            ],
        }
    )
    a = Combatant(name="Alice", character=character(action_rate=2), passives=(quick,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=3), random.Random(1))

    def pace(replay: ReplaySettings) -> str:
        data, _ = data_of(result, a, b, replay=replay)
        return data["fighters"][0]["waits"][0]["pace"]

    assert pace(ReplaySettings(usual_rate="card")) == "faster"
    assert pace(ReplaySettings(usual_rate="lasting")) == "usual"


def test_replay_places_several_fighters_per_side():
    team = [Combatant(name=n, character=character(), action_cards=(slow_gun(),)) for n in "ABC"]
    boss = Combatant(name="Boss", character=character())
    result = simulate([team, [boss]], CombatRules(time_limit=2), random.Random(1))
    data, _ = data_of(result, *team, boss)
    assert data["rows"] == 3
    assert data["result"] == "Draw!"
    assert [(f["name"], f["side"], f["offset"]) for f in data["fighters"]] == [
        ("A", 0, -1),
        ("B", 0, 0),
        ("C", 0, 1),
        ("Boss", 1, 0),
    ]
    assert {(a["offset"], a["target_offset"]) for a in data["attacks"]} == {(-1, 0), (0, 0), (1, 0)}


def test_replay_tells_fighters_with_the_same_name_apart():
    a = Combatant(id="1", name="Bob", character=character(), action_cards=(GUN,))
    b = Combatant(id="2", name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    data, _ = data_of(result, a, b)
    winner, loser = data["fighters"]
    assert (winner["name"], winner["won"], winner["health"]) == ("Bob", True, [])
    assert (loser["name"], loser["died"], len(loser["health"])) == ("Bob", True, 3)
    assert data["result"] == "Bob wins!"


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
        self.stages = Stages(self.bus, {**stages_of([loaded]), "other.show": "main"})
        self.ctx = FeatureContext[CardsSettings](
            loaded, self.bus, data_dir=tmp_path / "data", stages=self.stages
        )
        self.db_path = tmp_path / "data" / "cards.sqlite3"
        self.seen: list[Message] = []

        async def remember(message: Message) -> None:
            self.seen.append(message)

        for kind in (PlayCue, StopCue, SendChatMessage, CompleteRedemption, StageChanged):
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

    async def redeem(self, viewer: Viewer, redemption_id: str) -> None:
        """The *Wait for a duel* reward."""
        await self.ctx.handlers["cards.duel"](
            ActionTriggered(
                action="cards.duel",
                viewer=viewer,
                source="channel_points",
                redemption_id=redemption_id,
            )
        )

    def completed(self) -> dict[str, str]:
        """Redemption → outcome; each may only be completed once."""
        done = [
            (m.redemption_id, m.outcome) for m in self.seen if isinstance(m, CompleteRedemption)
        ]
        assert len(dict(done)) == len(done)
        return dict(done)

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
        "Bob: Bob needs a weapon or another card that deals damage.",
        "Carol, there is no challenge for you right now.",
        "Carol, there is no challenge for you right now.",
        "⚔️ Alice is looking for a duel! Type !accept within 60 seconds to fight.",
        "Alice, you can challenge again in 30 seconds.",
        "Carol: Carol needs a weapon or another card that deals damage.",
        "No duels yet. Challenge someone with !duel!",
    ]
    assert arena.rows("SELECT * FROM duels") == []


async def test_a_challenge_survives_an_accept_without_a_weapon(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.trigger("duel", ALICE)
    await arena.trigger("accept_duel", CAROL)
    assert arena.chat()[-1] == "Carol: Carol needs a weapon or another card that deals damage."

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


async def test_viewers_who_wait_at_the_same_time_are_all_matched(arena: Arena):
    dave = Viewer(id="4", login="dave", display_name="Dave")
    everyone = (ALICE, BOB, CAROL, dave)
    await arena.armed(*everyone)
    await asyncio.gather(*(arena.trigger("duel", viewer) for viewer in everyone))

    duels = arena.rows("SELECT player_a, player_b FROM duels")
    assert sorted(player for duel in duels for player in duel) == ["1", "2", "3", "4"]


async def test_two_who_wait_for_anyone_are_matched(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.trigger("duel", ALICE)
    await arena.trigger("duel", BOB)
    assert arena.rows("SELECT player_a, player_b FROM duels") == [("1", "2")]

    await arena.trigger("accept_duel", CAROL)  # neither of them waits any more
    assert "Carol, there is no challenge for you right now." in arena.chat()


@pytest.mark.parametrize(
    ("first", "second"), [(None, "@alice"), ("@bob", None), ("@bob", "@alice")]
)
async def test_a_named_opponent_who_waits_is_matched(
    arena: Arena, first: str | None, second: str | None
):
    await arena.armed(ALICE, BOB)
    await arena.trigger("duel", ALICE, first)
    await arena.trigger("duel", BOB, second)
    assert arena.rows("SELECT player_a, player_b FROM duels") == [("1", "2")]


async def test_a_challenge_for_someone_else_is_not_matched(arena: Arena):
    await arena.armed(ALICE, BOB, CAROL)
    await arena.trigger("duel", ALICE, "@bob")
    await arena.trigger("duel", CAROL)
    await arena.trigger("duel", BOB, "@dave")
    assert arena.rows("SELECT * FROM duels") == []


async def test_someone_waiting_without_a_weapon_is_passed_over(arena: Arena):
    await arena.armed(ALICE, BOB, CAROL)
    await arena.redeem(ALICE, "r-alice")
    with sqlite3.connect(arena.db_path) as db:
        db.execute("DELETE FROM loadouts WHERE player_id = ?", (ALICE.id,))
    await arena.redeem(BOB, "r-bob")
    assert arena.completed() == {}  # both wait
    await arena.trigger("duel", CAROL)
    assert arena.rows("SELECT player_a, player_b FROM duels") == [("2", "3")]
    assert arena.completed() == {"r-bob": "fulfilled"}


# --- The channel point reward ------------------------------------------------------------


def test_the_reward_ships_with_the_feature(arena: Arena):
    rewards = [t for t in arena.ctx.feature.triggers("duel") if isinstance(t, ChannelPointTrigger)]
    assert [(r.title, r.requires_input) for r in rewards] == [("Wait for a duel", False)]


async def test_redemptions_are_fulfilled_once_both_are_matched(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.redeem(ALICE, "r-1")
    assert arena.completed() == {}
    await arena.redeem(BOB, "r-2")
    assert arena.completed() == {"r-1": "fulfilled", "r-2": "fulfilled"}
    assert arena.rows("SELECT player_a, player_b FROM duels") == [("1", "2")]


async def test_a_redemption_is_fulfilled_when_someone_accepts(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.redeem(ALICE, "r-1")
    await arena.trigger("accept_duel", BOB)
    assert arena.completed() == {"r-1": "fulfilled"}


async def test_refused_redemptions_are_refunded(arena: Arena):
    await arena.armed(ALICE)
    await arena.redeem(CAROL, "r-no-weapon")
    await arena.redeem(ALICE, "r-1")
    await arena.redeem(ALICE, "r-cooldown")
    assert arena.completed() == {"r-no-weapon": "canceled", "r-cooldown": "canceled"}


async def test_a_redemption_is_refunded_if_nobody_comes(
    arena: Arena, monkeypatch: pytest.MonkeyPatch
):
    real_sleep = asyncio.sleep

    async def sleep(delay: float) -> None:
        await real_sleep(0.05 if delay == 60 else delay)  # challenge_timeout

    await arena.armed(ALICE, BOB)
    monkeypatch.setattr(asyncio, "sleep", sleep)
    await arena.redeem(ALICE, "r-1")
    assert arena.completed() == {}
    await real_sleep(0.2)
    assert arena.completed() == {"r-1": "canceled"}
    await arena.trigger("accept_duel", BOB)  # who was refunded doesn't fight
    assert arena.rows("SELECT * FROM duels") == []


async def test_a_replaced_redemption_is_refunded(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    arena = Arena(tmp_path, environ, FAST.replace("cooldown = 30", "cooldown = 0"))
    try:
        await arena.armed(ALICE, BOB)
        await arena.redeem(ALICE, "r-1")
        await arena.trigger("duel", ALICE, "@bob")
        assert arena.completed() == {"r-1": "canceled"}
    finally:
        await arena.ctx.close()


async def test_a_failed_fight_refunds_the_waiting_viewer(
    arena: Arena, monkeypatch: pytest.MonkeyPatch
):
    def fail(*_: object, **__: object) -> None:
        raise sqlite3.OperationalError("disk full")

    await arena.armed(ALICE, BOB)
    await arena.redeem(ALICE, "r-1")
    monkeypatch.setattr(store, "record_duel", fail)
    with pytest.raises(sqlite3.OperationalError):  # the game host refunds r-2 then
        await arena.redeem(BOB, "r-2")
    assert arena.completed() == {"r-1": "canceled"}


async def test_waiting_redemptions_are_refunded_before_twitch_stops(arena: Arena):
    await arena.armed(ALICE, BOB)
    await arena.redeem(ALICE, "r-1")
    await arena.bus.publish(ServiceStateChanged(service="overlay", state="stopping"))
    assert arena.completed() == {}
    await arena.bus.publish(ServiceStateChanged(service="twitch", state="stopping"))
    assert arena.completed() == {"r-1": "canceled"}
    await arena.trigger("accept_duel", BOB)
    assert arena.rows("SELECT * FROM duels") == []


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
        assert arena.chat()[-1] == "Carol, the arena is full. Try again in a moment."
        assert len(arena.rows("SELECT * FROM duels")) == 2
    finally:
        await arena.ctx.close()  # cancels the replay worker


async def test_a_replay_waits_for_the_show_of_another_feature(arena: Arena):
    await arena.armed(ALICE, BOB)
    async with arena.stages.book("other.show", "A big show"):
        await arena.trigger("duel", ALICE)
        await arena.trigger("accept_duel", BOB)
        waiting: list[str] = []
        async with asyncio.timeout(10):
            while not waiting:
                await asyncio.sleep(0.01)
                shown = [m for m in arena.seen if isinstance(m, StageChanged)]
                waiting = [show.title for m in shown[-1:] for show in m.waiting]
        assert waiting == ["Duel: Alice vs Bob"]
        assert arena.cues() == []
    await arena.until_chat("defeats")
    assert len(arena.cues()) == 1


async def test_the_result_of_a_cancelled_replay_is_posted_right_away(
    tmp_path: Path, data_dir: Path, environ: dict[str, str]
):
    slow = FAST.replace("speed = 1000", "speed = 0.001").replace("cooldown = 30", "cooldown = 0")
    arena = Arena(tmp_path, environ, slow)
    try:
        await arena.armed(ALICE, BOB, CAROL)
        for other in (BOB, CAROL):
            await arena.trigger("duel", ALICE)
            await arena.trigger("accept_duel", other)
        await arena.until_chat("Alice vs Bob: the duel begins")
        assert not any("defeats" in text for text in arena.chat())
        running = [m for m in arena.seen if isinstance(m, StageChanged)][-1].running
        assert running is not None
        assert arena.stages.cancel("main", running.show)
        await arena.until_chat("defeats")
        await arena.until_chat("Alice vs Carol: the duel begins")
        assert [m.cue for m in arena.seen if isinstance(m, StopCue)] == ["cards.duel"]
        assert len(arena.cues()) == 2
    finally:
        await arena.ctx.close()
