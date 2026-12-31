"""Duels: matchmaking rules, storage, the replays and the chat flow end to end."""

import asyncio
import random
import sqlite3
from collections.abc import AsyncGenerator, Sequence
from itertools import pairwise
from pathlib import Path
from typing import Any, cast

import pytest

from tg_contracts import (
    ActionTriggered,
    ChannelPointTrigger,
    CompleteRedemption,
    Message,
    OverlayReported,
    SendChatMessage,
    ServiceStateChanged,
    StageChanged,
    Viewer,
)
from tg_feature_cards import CardsGame, CardsSettings, feature, store
from tg_feature_cards.chat import CHAT_MESSAGE_LIMIT, fit_chat_message
from tg_feature_cards.combat_overlay.description import CardView, FighterView, Progress
from tg_feature_cards.combat_overlay.look import DuelLook
from tg_feature_cards.combat_overlay.replay import FightReplay, replay_of
from tg_feature_cards.domain import Card, Character, Passive, RuleCard, WeaponCard
from tg_feature_cards.domain.combat import Combatant, CombatResult, CombatRules, simulate
from tg_feature_cards.domain.duels import Challenges, Duelist
from tg_feature_cards.duels.chat import target_login
from tg_feature_cards.duels.settings import ReplaySettings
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


def replay(
    result: CombatResult,
    sides: Sequence[Sequence[Combatant]],
    game: CardsGame,
    **settings: Any,
) -> FightReplay:
    cards = {c.id: c for s in sides for f in s for c in (f.character, *f.action_cards, *f.passives)}
    images = {card_id: f"{card_id}.svg" for card_id in cards}

    class Game:  # only what a replay needs, for cards that aren't in a collection
        rarities = game.rarities
        sprites = game.sprites

        @staticmethod
        def image_of(card: Card) -> str:
            return images[card.id]

    return replay_of(result, sides, cast(CardsGame, Game), ReplaySettings.model_validate(settings))


def fighter_at(replay: FightReplay, time: float, name: str) -> FighterView:
    view = [step.view for step in replay.steps if step.view.time <= time][-1]
    return next(f for f in view.fighters.values() if f.name == name)


def card_at(replay: FightReplay, time: float, name: str, key: str) -> CardView:
    return (fighter_at(replay, time, name).cards or {})[key]


def events_of(replay: FightReplay, *kinds: str) -> list[dict[str, Any]]:
    events = [event.model_dump(exclude_none=True) for s in replay.steps for event in s.events]
    return [event for event in events if not kinds or event["type"] in kinds]


def told(replay: FightReplay, kind: str, *keys: str) -> list[tuple[Any, ...]]:
    return [tuple(e.get(key) for key in ("t", *keys)) for e in events_of(replay, kind)]


ALICE_KEY, BOB_KEY = "fighter:Alice", "fighter:Bob"


def test_a_replay_follows_combat_time_and_speed(demo_game: CardsGame):
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    assert result.duration == 3  # hits at 1, 2, 3

    shown = replay(result, [[a], [b]], demo_game, speed=2, intro_ms=500, outro_ms=1000)

    assert shown.end == 0.5 + 1.5 + 1
    first, last = shown.steps[0].view, shown.steps[-1].view
    assert (first.phase, first.since, first.until) == ("start", 0, 0.5)
    assert (last.phase, last.time, last.since, last.winner) == ("over", 2, 2, 0)
    assert last.headline == "Alice wins!"
    assert first.headline is None, "it doesn't tell how it ends"
    assert first.look == DuelLook().model_dump()
    phases = [step.view.phase for step in shown.steps]
    assert phases == ["start", *["fight"] * (len(phases) - 2), "over"]
    gun = card_at(shown, 0, "Alice", "action:0")
    assert (gun.name, gun.image, gun.place, gun.weapon_type) == (
        "Gun",
        "gun.svg",
        "action",
        "rifle",
    )
    assert [fighter_at(shown, t, "Bob").health for t in (0, 0.9, 1, 1.5, 2)] == [
        100,
        100,
        60,
        20,
        0,
    ]
    assert [fighter_at(shown, t, "Bob").alive for t in (1.9, 2)] == [True, False]
    assert told(shown, "attack", "by", "fighter", "outcome", "card", "text", "health") == [
        (1, ALICE_KEY, BOB_KEY, "hit", "action:0", "-40", 60),
        (1.5, ALICE_KEY, BOB_KEY, "hit", "action:0", "-40", 20),
        (2, ALICE_KEY, BOB_KEY, "hit", "action:0", "-40", 0),
    ]
    assert told(shown, "died", "fighter") == [(2, BOB_KEY)]


def test_without_an_intro_the_fight_begins_at_once(demo_game: CardsGame):
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    assert replay(result, [[a], [b]], demo_game, intro_ms=0).steps[0].view.phase == "fight"


def test_what_happens_together_is_one_step(demo_game: CardsGame):
    a = Combatant(name="Alice", character=character(action_rate=0.1), action_cards=(slow_gun(),))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))
    fine = replay(result, [[a], [b]], demo_game, step_ms=10)
    coarse = replay(result, [[a], [b]], demo_game, step_ms=1000)
    assert len(coarse.steps) < 8 < len(fine.steps)
    assert events_of(coarse) == events_of(fine), "nothing gets lost"
    assert coarse.steps[-1].view == fine.steps[-1].view
    for step, after in pairwise(coarse.steps):
        assert all(step.view.time < event.t <= after.view.time for event in after.events)


def test_a_replay_shows_healing_and_damage_without_an_attack(demo_game: CardsGame):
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
    shown = replay(result, [[a], [b]], demo_game, intro_ms=0)
    assert told(shown, "attack", "text", "health") == [(1, "-40", 60)]
    assert told(shown, "heal", "fighter", "text", "health") == [(1, BOB_KEY, "+15", 75)]
    assert told(shown, "damage", "fighter", "text", "health") == [(1, ALICE_KEY, "-7", 93)]
    assert fighter_at(shown, 1, "Bob").health == 75
    assert fighter_at(shown, 1, "Alice").health == 93


def test_a_replay_shows_health_that_drops_with_the_max_health(demo_game: CardsGame):
    curse = {"type": "modify", "stat": "max_health", "add": -30, "target": "enemies"}
    rules = [{"on": "before_attack", "effects": [curse], "max_fires": 1}]
    card = RuleCard.model_validate(
        {"id": "curse", "name": "Curse", "kind": "passive", "rarity": "common", "rules": rules}
    )
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,), passives=(card,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=1.2), random.Random(1))
    shown = replay(result, [[a], [b]], demo_game, intro_ms=0)
    assert told(shown, "capped", "health", "text") == [(1, 70, None)]
    assert fighter_at(shown, 1, "Bob").health == 30


def test_max_seconds_speeds_up_long_fights_only():
    assert ReplaySettings(speed=1).ms_per_second(100) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(10) == 1000
    assert ReplaySettings(speed=1, max_seconds=20).ms_per_second(40) == 500
    assert ReplaySettings(speed=4, max_seconds=20).ms_per_second(40) == 250


def test_a_replay_shows_used_consumables_and_draws(demo_game: CardsGame):
    smoke = demo_game.card_by_id["smoke_bomb"]
    assert isinstance(smoke, RuleCard)
    a = Combatant(name="Alice", character=character(), passives=(smoke, smoke))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))
    shown = replay(result, [[a], [b]], demo_game)
    last = shown.steps[-1].view
    assert (last.headline, last.outcome, last.winner) == ("Draw!", "draw", None)
    assert [(t, name) for t, name in told(shown, "rule", "name")] == [(1.5, "Smoke Bomb")] * 2
    for copy in ("passive:0", "passive:1"):
        assert not card_at(shown, 0, "Alice", copy).burned
        assert card_at(shown, 1.5, "Alice", copy).burned


def test_a_winning_team_is_named_together(demo_game: CardsGame):
    team = [Combatant(name=n, character=character(), action_cards=(GUN,)) for n in ("Ann", "Ben")]
    boss = Combatant(name="Boss", character=character())
    result = simulate([team, [boss]], CombatRules(), random.Random(1))
    shown = replay(result, [team, [boss]], demo_game)
    assert shown.steps[-1].view.headline == "Ann, Ben win!"
    assert [f.side for f in shown.steps[0].view.fighters.values()] == [0, 0, 1]


def test_a_replay_names_the_passive_not_the_card(demo_game: CardsGame):
    rules = [{"on": "hit", "effects": [{"type": "modify", "stat": "damage", "add": 1}]}]
    passive = Passive.model_validate({"name": "Warmed Up", "rules": rules})
    gun = GUN.model_copy(update={"passive": passive})
    a = Combatant(name="Alice", character=character(), action_cards=(gun,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=1), random.Random(1))
    shown = replay(result, [[a], [b]], demo_game)
    assert told(shown, "rule", "fighter", "name", "card") == [
        (2.5, ALICE_KEY, "Warmed Up", "action:0")
    ]


def test_a_replay_shows_a_blocked_hit_without_a_health_change(demo_game: CardsGame):
    rules = [{"on": "incoming_hit", "effects": [{"type": "block"}]}]
    armor = RuleCard.model_validate(
        {"id": "armor", "name": "Armor", "kind": "consumable", "rarity": "common", "rules": rules}
    )
    a = Combatant(name="Alice", character=character(), action_cards=(GUN,))
    b = Combatant(name="Bob", character=character(), passives=(armor,))
    result = simulate([[a], [b]], CombatRules(time_limit=2), random.Random(1))
    shown = replay(result, [[a], [b]], demo_game)
    assert told(shown, "attack", "outcome", "text") == [(2.5, "blocked", None), (3.5, "hit", "-40")]
    assert [fighter_at(shown, t, "Bob").health for t in (2.5, 3.5)] == [100, 60]


def slow_gun(**change: float) -> WeaponCard:
    return GUN.model_copy(update={"damage": 1, **change})


def test_a_replay_shows_the_progress_of_actions_and_weapons(demo_game: CardsGame):
    gun = slow_gun(cycle_time=1.5, max_loaded_ammo=2, reload_time=4)
    a = Combatant(name="Alice", character=character(), action_cards=(gun,))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(time_limit=5), random.Random(1))
    shown = replay(result, [[a], [b]], demo_game, intro_ms=0)

    assert fighter_at(shown, 0, "Alice").acts == Progress(since=0, until=1)
    assert fighter_at(shown, 1, "Alice").acts == Progress(since=1, until=2)
    assert [t for (t,) in told(shown, "attack")] == [1, 3]
    assert told(shown, "idle", "fighter")[:2] == [(2, ALICE_KEY), (4, ALICE_KEY)]
    assert card_at(shown, 0.9, "Alice", "action:0").cycling is None
    assert card_at(shown, 2, "Alice", "action:0").cycling == Progress(since=1, until=2.5)
    assert card_at(shown, 2.5, "Alice", "action:0").cycling is None
    # The fight ends during these two: they stop on the way.
    assert card_at(shown, 4, "Alice", "action:0").reloading == Progress(since=3, until=7)
    assert fighter_at(shown, 4, "Bob").acts == Progress(since=0, until=10)
    assert card_at(shown, 5, "Alice", "action:0").reloading is None
    assert fighter_at(shown, 5, "Bob").acts is None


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
    demo_game: CardsGame, speed: float, busy_below_ms: int, busy: bool
):
    a = Combatant(name="Alice", character=character(action_rate=0.4), action_cards=(slow_gun(),))
    b = Combatant(name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(time_limit=4), random.Random(1))
    shown = replay(
        result, [[a], [b]], demo_game, intro_ms=0, speed=speed, busy_below_ms=busy_below_ms
    )
    waits = [fighter_at(shown, step.view.time, "Alice").acts for step in shown.steps[:-1]]
    assert {wait.busy for wait in waits if wait} == {busy}
    if busy:
        assert len({wait.since for wait in waits if wait}) == 1


def test_what_faster_than_usual_compares_with_is_a_setting(demo_game: CardsGame):
    effects = [{"type": "modify", "stat": "action_rate", "multiply": 0.5}]
    rules = [{"on": "combat_start", "effects": effects}]
    quick = RuleCard.model_validate(
        {"id": "quick", "name": "Quick", "kind": "passive", "rarity": "common", "rules": rules}
    )
    a = Combatant(name="Alice", character=character(action_rate=2), passives=(quick,))
    b = Combatant(name="Bob", character=character())
    result = simulate([[a], [b]], CombatRules(time_limit=3), random.Random(1))

    def pace(usual_rate: str) -> str | None:
        shown = replay(result, [[a], [b]], demo_game, usual_rate=usual_rate, intro_ms=0)
        acts = fighter_at(shown, 0.5, "Alice").acts
        return acts and acts.pace

    assert pace("card") == "faster"
    assert pace("lasting") == "usual"


def test_a_replay_tells_fighters_with_the_same_name_apart(demo_game: CardsGame):
    a = Combatant(id="1", name="Bob", character=character(), action_cards=(GUN,))
    b = Combatant(id="2", name="Bob", character=character(action_rate=10))
    result = simulate([[a], [b]], CombatRules(), random.Random(1))
    last = replay(result, [[a], [b]], demo_game).steps[-1].view
    winner, loser = last.fighters["fighter:1"], last.fighters["fighter:2"]
    assert (winner.name, winner.alive, winner.health) == ("Bob", True, 100)
    assert (loser.name, loser.alive, loser.health) == ("Bob", False, 0)
    assert last.headline == "Bob wins!"


# --- Chat flow, with a real database -----------------------------------------------------

FAST = """
[settings.duels]
cooldown = 30
[settings.duels.replay]
speed = 1000
intro_ms = 0
outro_ms = 0
fade_ms = 0
[overlays.combat]
buffer_ms = 0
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

        for kind in (OverlayReported, SendChatMessage, CompleteRedemption, StageChanged):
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

    def shown(self) -> list[dict[str, Any]]:
        """How the overlay was when a replay began, and ``{}`` whenever it was cleared."""
        return [m.state for m in self.seen if isinstance(m, OverlayReported)]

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
    began, cleared = arena.shown()
    assert began["view"] == "duel"
    assert [f["name"] for f in began["fighters"].values()] == ["Alice", "Bob"]
    assert cleared == {}, "before the result is posted"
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

        assert len(arena.shown()) == 1  # the second replay waits for the first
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
        assert arena.shown() == []
    await arena.until_chat("defeats")
    assert len(arena.shown()) == 2, "shown and cleared"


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
        first, cleared, second = arena.shown()
        assert cleared == {}
        assert first["fight"] != second["fight"]
    finally:
        await arena.ctx.close()
