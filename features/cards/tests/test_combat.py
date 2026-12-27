"""The combat engine: stats, weapon states, Use weapon, the character loop and passives."""

import itertools
import random
import re
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from tg_feature_cards import CardsGame
from tg_feature_cards.domain import Character, RuleCard, WeaponCard
from tg_feature_cards.domain.balance import build_fighter, random_loadout
from tg_feature_cards.domain.combat import (
    Attack,
    CardBurned,
    Combat,
    Combatant,
    CombatEnded,
    CombatResult,
    CombatRules,
    CombatStarted,
    Cycling,
    DamageDealt,
    Died,
    FighterJoined,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    Modifier,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    RuleFired,
    TimelineEvent,
    Waiting,
    combatant,
    evaluate,
    simulate,
)
from tg_feature_cards.domain.rules import Rule, WeaponFilter
from tg_feature_cards.simulate import format_event, main, parse_fighter

RULES = CombatRules(time_limit=30)


def character(**stats: float) -> Character:
    base = {"max_health": 100, "accuracy": 100, "crit_chance": 0, "action_rate": 1.0}
    return Character.model_validate(
        {
            "id": "hero",
            "name": "Hero",
            "rarity": "common",
            "stats": base | stats,
            "slots": [{"id": "all", "name": "All", "amount": 10}],
        }
    )


def weapon(card_id: str = "gun", **fields: Any) -> WeaponCard:
    return WeaponCard.model_validate(
        {
            "id": card_id,
            "name": card_id.title(),
            "rarity": "common",
            "weapon_type": "rifle",
            "fire_mode": "single",
            "damage": 10,
            "accuracy": 100,
            "cycle_time": 0.5,
            "reload_time": 2,
            "max_loaded_ammo": 3,
            "crit_multiplier": 2,
        }
        | fields
    )


def passive_card(card_id: str, *rules: dict[str, Any], kind: str = "passive") -> RuleCard:
    return RuleCard.model_validate(
        {"id": card_id, "name": card_id.title(), "kind": kind, "rarity": "common", "rules": rules}
    )


def fighter(
    name: str,
    weapons: tuple[WeaponCard, ...] = (),
    passives: tuple[RuleCard, ...] = (),
    **stats: float,
) -> Combatant:
    return Combatant(
        name=name, character=character(**stats), action_cards=weapons, passives=passives
    )


def target(**stats: float) -> Combatant:
    """A sandbag: lots of health, no weapons."""
    return Combatant(name="Dummy", character=character(**({"max_health": 10_000} | stats)))


def duel(a: Combatant, b: Combatant, seed: int = 1, rules: CombatRules = RULES) -> CombatResult:
    return simulate([[a], [b]], rules, random.Random(seed))


def of_type[E](result: CombatResult, kind: type[E]) -> list[E]:
    return [event for event in result.timeline if isinstance(event, kind)]


def attacks(result: CombatResult, by: str = "Hero") -> list[Attack]:
    return [event for event in of_type(result, Attack) if event.fighter == by]


@pytest.fixture
def shipped(demo_game: CardsGame) -> CardsGame:
    return demo_game


def shipped_passive(settings: CardsGame, card_id: str) -> RuleCard:
    card = settings.card_by_id[card_id]
    assert isinstance(card, RuleCard)
    return card


# --- Stats and modifiers ---------------------------------------------------------------


def test_adds_come_before_multiplies():
    modifiers = [
        Modifier(stat="damage", multiply=2),
        Modifier(stat="damage", add=5),
        Modifier(stat="damage", multiply=1.5),
        Modifier(stat="accuracy", add=100),  # another stat: ignored
    ]
    assert evaluate("damage", 10, modifiers, None) == (10 + 5) * 2 * 1.5


def test_values_stay_within_their_limits():
    assert evaluate("accuracy", 90, [Modifier(stat="accuracy", add=30)], None) == 100
    assert evaluate("crit_chance", 10, [Modifier(stat="crit_chance", add=-30)], None) == 0
    assert evaluate("damage", 10, [Modifier(stat="damage", add=-30)], None) == 0
    assert evaluate("max_health", 10, [Modifier(stat="max_health", multiply=0)], None) == 1


def test_weapon_filtered_modifiers_only_count_for_matching_weapons():
    revolver = weapon("revolver", weapon_type="revolver", fire_mode="double")
    rifle = weapon("rifle")
    only = WeaponFilter(weapon_types=("revolver",), fire_modes=("double",))
    modifiers = [Modifier(stat="accuracy", add=-20, only=only)]

    assert evaluate("accuracy", 80, modifiers, revolver) == 60
    assert evaluate("accuracy", 80, modifiers, rifle) == 80
    assert evaluate("accuracy", 80, modifiers, None) == 80


# --- Use weapon --------------------------------------------------------------------------


def test_hit_chance_is_character_accuracy_times_weapon_accuracy():
    hero = fighter("Hero", (weapon(accuracy=75),), accuracy=80)
    shots = attacks(duel(hero, target()))
    assert {shot.hit_chance for shot in shots} == {60}
    hits = sum(shot.hit for shot in shots)
    assert 0 < hits < len(shots)  # some miss, some hit


def test_sure_hits_and_sure_misses():
    sure = attacks(duel(fighter("Hero", (weapon(),)), target()))
    never = attacks(duel(fighter("Hero", (weapon(),), accuracy=0), target()))
    assert all(shot.hit and shot.damage == 10 for shot in sure)
    assert not any(shot.hit for shot in never)
    assert all(shot.damage == 0 for shot in never)


def test_a_critical_hit_multiplies_the_damage():
    always = attacks(
        duel(fighter("Hero", (weapon(crit_multiplier=2.5),), crit_chance=100), target())
    )
    never = attacks(duel(fighter("Hero", (weapon(),), crit_chance=0), target()))
    assert all(shot.crit and shot.damage == 25 for shot in always)
    assert not any(shot.crit for shot in never)


def test_damage_lowers_the_targets_health_until_it_dies():
    result = duel(fighter("Hero", (weapon(damage=40, max_loaded_ammo=0),)), target(max_health=100))
    assert [shot.target_health for shot in attacks(result)] == [60, 20, 0]
    assert of_type(result, Died)[0].fighter == "Dummy"
    assert result.winner == 0
    assert result.health == {"Hero": 100, "Dummy": 0}
    assert result.timeline[-1] == CombatEnded(t=3.0, winner=0, reason="victory")


# --- Weapon states -----------------------------------------------------------------------


def test_weapons_start_loaded_and_reload_after_the_last_shot():
    # cycle 0.5 s, reload 2 s, 3 ammo, one action per second.
    result = duel(fighter("Hero", (weapon(),)), target())
    shots = attacks(result)
    assert [shot.ammo for shot in shots[:4]] == [2, 1, 0, 2]
    # Shot 3 at 3.0 empties it: reloading until 5.0, then cycling until 5.5, ready at 6.0.
    assert [shot.t for shot in shots[:4]] == [1.0, 2.0, 3.0, 6.0]
    assert of_type(result, Reloading)[0] == Reloading(
        t=3.0, fighter="Hero", weapon="gun", slot=0, until=5.0
    )
    assert of_type(result, Reloaded)[0].t == 5.0


def test_a_weapon_is_not_ready_while_cycling():
    # Cycling takes 1.5 s but the character acts every second: every second action idles.
    result = duel(fighter("Hero", (weapon(cycle_time=1.5, max_loaded_ammo=0),)), target())
    assert [shot.t for shot in attacks(result)[:3]] == [1.0, 3.0, 5.0]


def test_max_loaded_ammo_0_never_reloads():
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),)), target())
    assert {shot.ammo for shot in attacks(result)} == {None}
    assert of_type(result, Reloading) == []


def test_the_first_ready_weapon_in_slot_order_is_used():
    slow = weapon("slow", cycle_time=2.5, max_loaded_ammo=0)
    backup = weapon("backup", max_loaded_ammo=0)
    result = duel(fighter("Hero", (slow, backup)), target())
    # slow at 1, cycling until 3.5: backup at 2 and 3, slow again at 4.
    assert [shot.weapon for shot in attacks(result)[:4]] == ["slow", "backup", "backup", "slow"]


# --- The character loop ------------------------------------------------------------------


def test_everyone_acts_after_their_first_action_rate_wait():
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),), action_rate=0.7), target())
    assert [shot.t for shot in attacks(result)[:3]] == [0.7, 1.4, 2.1]


def test_without_weapons_nobody_wins_and_the_time_limit_makes_it_a_draw():
    result = duel(fighter("Hero"), target(), rules=CombatRules(time_limit=12))
    assert result.winner is None
    assert result.duration == 12
    assert result.timeline[-1] == CombatEnded(t=12, winner=None, reason="time_limit")


def test_the_same_seed_gives_the_same_fight():
    a = fighter("Hero", (weapon(accuracy=50),), crit_chance=30)
    b = fighter("Foe", (weapon(accuracy=50),), crit_chance=30)
    assert duel(a, b, seed=5) == duel(a, b, seed=5)
    assert duel(a, b, seed=5) != duel(a, b, seed=6)


def test_initiative_decides_simultaneous_actions_and_the_dead_dont_act():
    # Both kill with the first shot at t=1: only the one with initiative gets to shoot.
    gun = (weapon(damage=1000),)
    results = [duel(fighter("Hero", gun), fighter("Foe", gun), seed=seed) for seed in range(40)]
    for result in results:
        [shot] = of_type(result, Attack)
        assert result.timeline[0].type == "combat_started"
        assert shot.fighter == result.timeline[0].initiative[0]  # type: ignore[union-attr]
    wins = Counter(result.winner for result in results)
    assert wins[0] > 5
    assert wins[1] > 5


def test_allies_are_the_living_teammates_without_the_owner():
    cheer = passive_card(
        "cheer",
        {"on": "hit", "effects": [modify("damage", add=1, target="allies", stack="x")]},
        {"on": "miss", "effects": [{"type": "reset", "stack": "x", "target": "allies"}]},
    )
    hero = fighter("Hero", (weapon(damage=1, max_loaded_ammo=0),), (cheer,))
    combat = Combat(
        [[hero, fighter("Friend"), fighter("Dead")], [target()]], RULES, random.Random(1)
    )
    combat.fighters[2].alive = False
    combat.advance(1)
    added = [e for e in combat.take_events() if isinstance(e, ModifierAdded)]
    assert [(e.source, e.fighter) for e in added] == [("Hero", "Friend")]
    combat.fighters[0].character = character(accuracy=0)
    combat.advance(3)
    ended = [e for e in combat.take_events() if isinstance(e, ModifierEnded)]
    assert [(e.fighter, e.reason) for e in ended] == [("Friend", "reset")]


def test_an_effect_for_allies_does_nothing_in_a_duel():
    cheer = passive_card(
        "cheer", {"on": "combat_start", "effects": [modify("damage", add=1, target="allies")]}
    )
    result = duel(fighter("Hero", (weapon(),), (cheer,)), target())
    assert len(of_type(result, RuleFired)) == 1
    assert of_type(result, ModifierAdded) == []


def test_a_side_loses_when_all_of_it_are_dead():
    gun = (weapon(damage=60, max_loaded_ammo=0),)
    result = simulate(
        [[fighter("Hero", gun, action_rate=0.5)], [target(max_health=100), fighter("Second")]],
        RULES,
        random.Random(1),
    )
    assert Counter(shot.target for shot in attacks(result)) == {"Dummy": 2, "Second": 2}
    assert result.winner == 0


def test_fights_need_two_sides_with_unique_ids():
    with pytest.raises(ValueError, match="two sides"):
        simulate([[fighter("Hero")]], RULES, random.Random())
    with pytest.raises(ValueError, match="unique"):
        simulate([[fighter("Hero")], [fighter("Hero")]], RULES, random.Random())


def test_combatant_takes_cards_from_a_loadout_in_slot_order():
    hero = Character.model_validate(
        {
            "id": "hero",
            "name": "Hero",
            "rarity": "common",
            "stats": {"max_health": 1, "accuracy": 1, "crit_chance": 1, "action_rate": 1},
            "slots": [
                {"id": "weapons", "name": "W", "amount": 2, "kinds": ["weapon"]},
                {"id": "any", "name": "A", "amount": 2},
            ],
        }
    )
    cards = {"a": weapon("a"), "b": weapon("b"), "lucky": passive_card("lucky")}
    loadout = {"any": ["lucky", "b"], "weapons": ["a"], "gone": ["a"]}
    result = combatant("Hero", hero, loadout, cards)
    assert [card.id for card in result.action_cards] == ["a", "b"]
    assert [card.id for card in result.passives] == ["lucky"]


def test_the_timeline_tells_when_fighters_act_and_weapons_are_ready():
    hero = fighter("Hero", (weapon(cycle_time=1.5, max_loaded_ammo=0),))
    result = duel(hero, target(), rules=CombatRules(time_limit=4))
    waits = [event for event in of_type(result, Waiting) if event.fighter == "Hero"]
    assert [(wait.t, wait.until) for wait in waits] == [(0, 1), (1, 2), (2, 3), (3, 4), (4, 5)]
    assert [(event.t, event.until) for event in of_type(result, Cycling)] == [(1, 2.5), (3, 4.5)]
    # The weapon isn't ready at 2 s and 4 s.
    assert [event.t for event in of_type(result, Idled) if event.fighter == "Hero"] == [2, 4]


def test_a_wait_tells_what_the_action_rate_usually_is():
    def faster(multiply: float, **fields: float) -> dict[str, Any]:
        effect = {"type": "modify", "stat": "action_rate", "multiply": multiply} | fields
        return {"on": "combat_start", "effects": [effect]}

    hero = fighter(
        "Hero",
        (),
        (passive_card("always", faster(0.5)), passive_card("brief", faster(0.5, duration=1))),
    )
    waits = [event for event in of_type(duel(hero, target()), Waiting) if event.fighter == "Hero"]
    assert {wait.base_rate for wait in waits} == {1}
    assert {wait.lasting_rate for wait in waits} == {0.5}
    assert waits[0].until - waits[0].t == 0.25  # both passives
    assert waits[-1].until - waits[-1].t == 0.5  # the brief one is over


def test_the_timeline_is_json_for_the_overlay():
    result = duel(fighter("Hero", (weapon(),)), target(max_health=20))
    data = result.model_dump(mode="json")
    assert data["timeline"][0]["type"] == "combat_started"
    restored = TypeAdapter(tuple[TimelineEvent, ...]).validate_python(data["timeline"])
    assert restored == result.timeline


# --- Passive building blocks ---------------------------------------------------------------


def test_consumables_fire_once_and_are_reported_as_used_up():
    lucky = passive_card(
        "lucky",
        {"on": "hit", "effects": [{"type": "modify", "stat": "damage", "add": 1}]},
        kind="consumable",
    )
    result = duel(fighter("Hero", (weapon(),), (lucky,)), target())
    assert len(of_type(result, RuleFired)) == 1
    assert of_type(result, CardBurned) == [CardBurned(t=1.0, fighter="Hero", card="lucky")]
    assert result.burned == {"Hero": ("lucky",), "Dummy": ()}


def test_trigger_weapon_filters_limit_rules_to_attacks_with_those_weapons():
    rule = {
        "on": "before_attack",
        "weapon_types": ["revolver"],
        "effects": [{"type": "modify", "stat": "damage", "add": 1}],
    }
    revolver = weapon("revolver", weapon_type="revolver", cycle_time=1.5, max_loaded_ammo=0)
    rifle = weapon("rifle", cycle_time=1.5, max_loaded_ammo=0)
    result = duel(fighter("Hero", (revolver, rifle), (passive_card("t", rule),)), target())
    fired_at = [event.t for event in of_type(result, RuleFired)]
    revolver_at = [shot.t for shot in attacks(result) if shot.weapon == "revolver"]
    assert fired_at == revolver_at


def test_damage_taken_fires_for_the_target():
    hurt = passive_card(
        "hurt", {"on": "damage_taken", "effects": [{"type": "modify", "stat": "damage", "add": 1}]}
    )
    result = duel(fighter("Hero", (weapon(),)), fighter("Dummy", passives=(hurt,), max_health=50))
    assert [event.fighter for event in of_type(result, RuleFired)] == ["Dummy"] * 4


BLOCK = {"type": "block"}


@pytest.mark.parametrize(("trigger", "crit_chance"), [("incoming_hit", 0), ("incoming_crit", 100)])
def test_a_block_stops_one_hit_of_its_kind(trigger: str, crit_chance: float):
    armor = passive_card("armor", {"on": trigger, "effects": [BLOCK]}, kind="consumable")
    on_hit = passive_card("eager", {"on": "hit", "effects": [{"type": "set_health", "health": 1}]})
    on_miss = passive_card(
        "sorry", {"on": "miss", "effects": [{"type": "set_health", "health": 1}]}
    )
    hero = fighter("Hero", (weapon(),), (on_hit, on_miss), crit_chance=crit_chance)
    # Two copies: only one is used up per hit.
    result = duel(hero, fighter("Dummy", passives=(armor, armor), max_health=1000))
    shots = attacks(result)
    assert [shot.blocked for shot in shots[:3]] == [True, True, False]
    assert [shot.damage > 0 for shot in shots[:3]] == [False, False, True]
    assert shots[1].target_health == 1000
    assert [event.t for event in of_type(result, CardBurned)] == [shots[0].t, shots[1].t]
    # A blocked hit is neither a hit nor a miss for the attacker's passives.
    assert min(e.t for e in of_type(result, RuleFired) if e.fighter == "Hero") == shots[2].t


@pytest.mark.parametrize(("trigger", "crit_chance"), [("incoming_hit", 100), ("incoming_crit", 0)])
def test_a_block_ignores_the_other_kind_of_hit(trigger: str, crit_chance: float):
    armor = passive_card("armor", {"on": trigger, "effects": [BLOCK]}, kind="consumable")
    hero = fighter("Hero", (weapon(),), crit_chance=crit_chance)
    result = duel(hero, fighter("Dummy", passives=(armor,), max_health=50))
    assert not of_type(result, RuleFired)
    assert not any(shot.blocked for shot in attacks(result))


def test_a_block_does_not_use_up_lethal_damage_passives():
    armor = passive_card("armor", {"on": "incoming_hit", "effects": [BLOCK]}, kind="consumable")
    saved = passive_card(
        "saved",
        {"on": "lethal_damage", "effects": [{"type": "set_health", "health": 1}]},
        kind="consumable",
    )
    hero = fighter("Hero", (weapon(damage=500),))
    result = duel(hero, fighter("Dummy", passives=(armor, saved)))
    burned = [(event.card, event.t) for event in of_type(result, CardBurned)]
    assert burned == [("armor", 1.0), ("saved", 2.0)]


def test_health_below_waits_until_health_is_low():
    rush = passive_card(
        "rush",
        {
            "on": "damage_taken",
            "health_below": 30,
            "effects": [{"type": "modify", "stat": "action_rate", "multiply": 0.5}],
        },
        kind="consumable",
    )
    result = duel(fighter("Hero", (weapon(damage=35),)), fighter("Dummy", passives=(rush,)))
    # 100 -> 65 -> 30 (not below 30 %) -> dead: never fires.
    assert not of_type(result, RuleFired)
    result = duel(fighter("Hero", (weapon(damage=36),)), fighter("Dummy", passives=(rush,)))
    assert [event.t for event in of_type(result, RuleFired)] == [attacks(result)[1].t]


def test_a_stack_set_on_hit_and_reset_on_miss_only_speeds_up_reloads_after_a_hit():
    """The pattern of the Excited card."""
    excited = passive_card(
        "excited",
        {
            "on": "hit",
            "effects": [{"type": "modify", "stat": "reload_time", "multiply": 0.5, "stack": "e"}],
        },
        {"on": "miss", "effects": [{"type": "reset", "stack": "e"}]},
    )
    result = duel(fighter("Hero", (weapon(accuracy=50),), (excited,)), target())
    last_hit = {shot.t: shot.hit for shot in attacks(result) if shot.ammo == 0}
    times = {event.t: event.until - event.t for event in of_type(result, Reloading)}
    assert set(last_hit.values()) == {True, False}
    for t, hit in last_hit.items():
        assert times[t] == pytest.approx(1.0 if hit else 2.0)


def test_rules_are_validated():
    with pytest.raises(ValidationError, match="`block` only works"):
        Rule.model_validate({"on": "hit", "effects": [BLOCK]})
    with pytest.raises(ValidationError, match="`health_below` only works"):
        Rule.model_validate({"on": "incoming_hit", "health_below": 30, "effects": [BLOCK]})
    with pytest.raises(ValidationError, match="combat_start"):
        Rule.model_validate(
            {
                "on": "combat_start",
                "weapon_types": ["rifle"],
                "effects": [{"type": "set_health", "health": 1}],
            }
        )
    with pytest.raises(ValidationError, match="`add` or `multiply`"):
        Rule.model_validate({"on": "hit", "effects": [{"type": "modify", "stat": "damage"}]})
    with pytest.raises(ValidationError):
        Rule.model_validate({"on": "sneeze", "effects": [{"type": "set_health", "health": 1}]})


def test_catalog_checks_weapon_types_in_rules(shipped: CardsGame):
    raw = shipped.model_dump()
    raw["cards"] = [
        *raw["cards"],
        {
            "id": "bad",
            "name": "Bad",
            "kind": "passive",
            "rarity": "common",
            "rules": [
                {
                    "on": "hit",
                    "effects": [
                        {"type": "modify", "stat": "damage", "add": 1, "weapon_types": ["laser"]}
                    ],
                }
            ],
        },
    ]
    with pytest.raises(ValidationError, match="unknown weapon_types laser"):
        CardsGame.model_validate(raw)


# --- The shipped example passives ----------------------------------------------------------


def test_quick_hand_makes_the_action_rate_faster(shipped: CardsGame):
    quick = shipped_passive(shipped, "quick_hand")
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),), (quick,)), target())
    assert [shot.t for shot in attacks(result)[:3]] == [0.8, 1.6, 2.4]


def test_scoped_weapon_helps_rifles_and_slows_the_action_rate(shipped: CardsGame):
    scoped = shipped_passive(shipped, "scoped_weapon")
    rifle = weapon("rifle", cycle_time=0, max_loaded_ammo=0, accuracy=50)
    pistol = weapon("pistol", weapon_type="pistol", cycle_time=0, max_loaded_ammo=0, accuracy=50)
    stats = {"accuracy": 80.0, "crit_chance": 10.0}
    with_rifle = attacks(duel(fighter("Hero", (rifle,), (scoped,), **stats), target()))
    with_pistol = attacks(duel(fighter("Hero", (pistol,), (scoped,), **stats), target()))

    assert with_rifle[0].hit_chance == (80 + 10) * 50 / 100
    assert with_pistol[0].hit_chance == 80 * 50 / 100
    assert [shot.t for shot in with_pistol[:2]] == [1.15, 2.3]
    rifle_crits = sum(shot.crit for shot in with_rifle) / sum(shot.hit for shot in with_rifle)
    assert rifle_crits > 0.15  # 25 % instead of 10 %


def test_fanning_speeds_up_double_action_revolvers_but_makes_them_less_accurate(
    shipped: CardsGame,
):
    fanning = shipped_passive(shipped, "fanning")
    revolver = weapon(
        "revolver", weapon_type="revolver", fire_mode="double", cycle_time=0.6, max_loaded_ammo=0
    )
    rifle = weapon("rifle", cycle_time=0.6, max_loaded_ammo=0)
    fanned = attacks(duel(fighter("Hero", (revolver,), (fanning,)), target()))
    plain = attacks(duel(fighter("Hero", (rifle,), (fanning,)), target()))

    # The wait after a revolver shot is halved (1.0 → 0.5), cycling too (0.6 → 0.3).
    assert [shot.t for shot in fanned[:3]] == [1.0, 1.5, 2.0]
    assert {shot.hit_chance for shot in fanned} == {70}
    assert [shot.t for shot in plain[:3]] == [1.0, 2.0, 3.0]
    assert {shot.hit_chance for shot in plain} == {100}


def test_unnamed_stacks_crit_chance_on_hits_and_resets_on_a_miss(shipped: CardsGame):
    unnamed = shipped_passive(shipped, "unnamed")
    result = duel(
        fighter("Hero", (weapon(accuracy=70, max_loaded_ammo=0),), (unnamed,)),
        target(),
        rules=CombatRules(time_limit=60),
    )
    added = of_type(result, ModifierAdded)
    resets = of_type(result, ModifierEnded)
    assert {event.stat for event in added} == {"crit_chance"}
    assert resets
    assert {event.reason for event in resets} == {"reset"}
    # After every miss with stacks, the stacks are gone: the next hit starts at 1 again.
    shots = attacks(result)
    for miss, after in itertools.pairwise(shots):
        if not miss.hit and after.hit:
            first = next(event for event in added if event.t == after.t)
            assert first.stacks == 1


def test_unnamed_stops_at_max_stacks(shipped: CardsGame):
    unnamed = shipped_passive(shipped, "unnamed")
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),), (unnamed,)), target())
    stacks = [event.stacks for event in of_type(result, ModifierAdded)]
    assert stacks[:12] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 10]


def test_smoke_bomb_lowers_the_enemies_accuracy_for_3_seconds(shipped: CardsGame):
    smoke = shipped_passive(shipped, "smoke_bomb")
    hero = fighter("Hero", (weapon(max_loaded_ammo=0),), (smoke,))
    foe = fighter("Foe", (weapon(max_loaded_ammo=0, damage=0),), max_health=10_000)
    result = duel(hero, foe)

    assert result.burned["Hero"] == ("smoke_bomb",)
    foe_shots = attacks(result, by="Foe")
    assert [(shot.t, shot.hit_chance) for shot in foe_shots[:4]] == [
        (1.0, 60),
        (2.0, 60),
        (3.0, 100),  # it ended at 3.0, before the actions at 3.0
        (4.0, 100),
    ]
    assert {shot.hit_chance for shot in attacks(result)} == {100}  # the owner isn't affected
    assert of_type(result, ModifierEnded)[0].reason == "expired"


def test_resilience_survives_one_killing_blow(shipped: CardsGame):
    resilience = shipped_passive(shipped, "resilience")
    hero = fighter("Hero", (weapon(damage=60, max_loaded_ammo=0),))
    foe = fighter("Foe", passives=(resilience, resilience), max_health=100)
    result = duel(hero, foe)

    assert [shot.target_health for shot in attacks(result)] == [40, 0, 0, 0]
    assert of_type(result, HealthSet) == [
        HealthSet(t=2.0, fighter="Foe", card="resilience", health=1),
        HealthSet(t=3.0, fighter="Foe", card="resilience", health=1),
    ]
    # One copy saves them; the second one fires on the next killing blow.
    assert of_type(result, CardBurned) == [
        CardBurned(t=2.0, fighter="Foe", card="resilience"),
        CardBurned(t=3.0, fighter="Foe", card="resilience"),
    ]
    assert of_type(result, Died) == [Died(t=4.0, fighter="Foe")]
    assert result.winner == 0
    assert result.burned["Foe"] == ("resilience", "resilience")


def test_resilience_burns_only_one_copy_per_killing_blow(shipped: CardsGame):
    resilience = shipped_passive(shipped, "resilience")
    hero = fighter("Hero", (weapon(damage=60, max_loaded_ammo=0),), action_rate=1)
    foe = fighter("Foe", passives=(resilience, resilience), max_health=100)
    result = duel(hero, foe, rules=CombatRules(time_limit=2.5))
    assert result.burned["Foe"] == ("resilience",)
    assert result.health["Foe"] == 1
    assert result.winner is None


# --- Passives ------------------------------------------------------------------------------


def passive(*rules: dict[str, Any], name: str = "Knack") -> dict[str, Any]:
    return {"name": name, "rules": rules}


def modify(stat: str, **fields: Any) -> dict[str, Any]:
    return {"type": "modify", "stat": stat} | fields


def with_passive(who: Combatant, *rules: dict[str, Any]) -> Combatant:
    hero = Character.model_validate(who.character.model_dump() | {"passive": passive(*rules)})
    return replace(who, character=hero)


def test_a_weapons_passive_reacts_to_and_changes_only_that_weapon():
    keen = passive({"on": "hit", "effects": [modify("damage", add=5)]})
    # Same type and even the same card: only the slot tells the two apart.
    for other in (weapon("other"), weapon("keen", passive=keen)):
        hero = fighter("Hero", (weapon("keen", passive=keen, cycle_time=1.5), other))
        shots = attacks(duel(hero, target(), rules=CombatRules(time_limit=4)))
        assert [shot.slot for shot in shots] == [0, 1, 0, 1]
        second = 15 if other.passive else 10
        assert [shot.damage for shot in shots] == [10, 10, 15, second]


def test_any_weapon_on_a_rule_reacts_to_all_the_owners_weapons():
    keen = passive({"on": "hit", "any_weapon": True, "effects": [modify("damage", add=5)]})
    hero = fighter("Hero", (weapon("keen", passive=keen, cycle_time=1.5), weapon("other")))
    shots = attacks(duel(hero, target(), rules=CombatRules(time_limit=4)))
    # Every hit counts, but only the weapon with the passive gets stronger.
    assert [(shot.weapon, shot.damage) for shot in shots] == [
        ("keen", 10),
        ("other", 10),
        ("keen", 20),
        ("other", 10),
    ]


def test_any_weapon_on_an_effect_applies_beyond_the_weapon():
    guard = passive(
        {
            "on": "combat_start",
            "effects": [
                modify("max_health", add=20, any_weapon=True),
                modify("damage", add=1, any_weapon=True),
                modify("accuracy", multiply=0.5, target="enemies", any_weapon=True),
            ],
        }
    )
    hero = fighter("Hero", (weapon("guard", passive=guard, cycle_time=9), weapon("other")))
    foe = fighter("Foe", (weapon(),), max_health=1000)
    result = duel(hero, foe, rules=CombatRules(time_limit=2))
    [started] = of_type(result, CombatStarted)
    assert started.fighters[0].max_health == 120
    assert [shot.damage for shot in attacks(result)] == [11, 11]
    assert attacks(result, "Foe")[0].hit_chance == 50


def test_copies_of_a_weapon_have_their_own_stacks_and_limits():
    # Slot 0 always hits, slot 1 always misses and resets: that must not touch slot 0's stacks.
    rules = (
        {"on": "hit", "effects": [modify("damage", add=5, stack="s", max_stacks=3)]},
        {"on": "miss", "effects": [{"type": "reset", "stack": "s"}]},
    )
    good = weapon("good", passive=passive(*rules), cycle_time=1.5)
    bad = weapon("bad", passive=passive(*rules), accuracy=0)
    result = duel(fighter("Hero", (good, bad)), target(), rules=CombatRules(time_limit=5))
    assert [s.damage for s in attacks(result) if s.weapon == "good"] == [10, 15, 20]
    assert not of_type(result, ModifierEnded)

    once = passive({"on": "hit", "max_fires": 1, "effects": [modify("damage", add=5)]})
    gun = weapon("gun", passive=once, cycle_time=1.5)
    result = duel(fighter("Hero", (gun, gun)), target(), rules=CombatRules(time_limit=6))
    assert len(of_type(result, RuleFired)) == 2
    assert [shot.damage for shot in attacks(result)] == [10, 10, 15, 15, 15, 15]


def test_max_fires_limits_a_characters_passive_per_fight():
    save = {"on": "lethal_damage", "effects": [{"type": "set_health", "health": 1}]}
    hero = fighter("Hero", (weapon(damage=500),))
    rules = CombatRules(time_limit=10)
    foe = fighter("Foe", max_health=50)

    result = duel(hero, with_passive(foe, save | {"max_fires": 2}), rules=rules)
    assert len(of_type(result, HealthSet)) == 2
    assert result.winner == 0
    assert result.burned["Foe"] == ()
    # Every fight starts counting anew.
    again = duel(hero, with_passive(foe, save | {"max_fires": 2}), rules=rules)
    assert again == result


def test_max_fires_counts_each_rule_and_each_copy_of_a_passive():
    skull = passive_card(
        "skull",
        {"on": "incoming_hit", "max_fires": 1, "effects": [{"type": "block"}]},
        {"on": "damage_taken", "effects": [modify("damage", add=1)]},
    )
    result = duel(
        fighter("Hero", (weapon(max_loaded_ammo=0),)),
        fighter("Foe", passives=(skull, skull)),
        rules=CombatRules(time_limit=4),
    )
    assert [shot.blocked for shot in attacks(result)] == [True, True, False, False]
    assert result.burned["Foe"] == ()


def test_rules_fire_in_the_order_character_weapons_passives():
    start = {"on": "combat_start", "effects": [modify("crit_chance", add=1)]}
    hero = with_passive(
        fighter(
            "Hero",
            (weapon("one", passive=passive(start)), weapon("two", passive=passive(start))),
            (passive_card("last", start),),
        ),
        start,
    )
    fired = of_type(duel(hero, target()), RuleFired)
    assert [event.card for event in fired] == ["hero", "one", "two", "last"]


def test_a_saving_passive_spares_the_consumable():
    save = {"on": "lethal_damage", "effects": [{"type": "set_health", "health": 1}]}
    foe = with_passive(
        fighter("Foe", passives=(passive_card("burn", save, kind="consumable"),)),
        save | {"max_fires": 1},
    )
    hero = fighter("Hero", (weapon(damage=500),))
    assert duel(hero, foe, rules=CombatRules(time_limit=1)).burned["Foe"] == ()
    assert duel(hero, foe, rules=CombatRules(time_limit=2)).burned["Foe"] == ("burn",)


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        ({"on": "combat_start", "effects": [modify("max_health", add=5)]}, "any_weapon"),
        ({"on": "hit", "effects": [modify("accuracy", add=-5, target="enemies")]}, "any_weapon"),
        ({"on": "hit", "effects": [modify("damage", add=5, weapon_types=["melee"])]}, "filters"),
        ({"on": "hit", "weapon_types": ["melee"], "effects": [modify("damage", add=5)]}, "filters"),
        (
            {"on": "damage_taken", "any_weapon": True, "effects": [modify("damage", add=5)]},
            "damage_taken",
        ),
        ({"on": "hit", "max_fires": 0, "effects": [modify("damage", add=5)]}, "max_fires"),
    ],
)
def test_weapon_passives_that_could_never_work_are_refused(rule: dict[str, Any], message: str):
    with pytest.raises(ValidationError, match=message):
        weapon(passive=passive(rule))


@pytest.mark.parametrize(
    "rule",
    [
        {"on": "hit", "any_weapon": True, "effects": [modify("damage", add=5)]},
        {"on": "hit", "effects": [modify("damage", add=5, any_weapon=True)]},
    ],
)
def test_any_weapon_is_only_for_weapon_passives(rule: dict[str, Any]):
    with pytest.raises(ValidationError, match="only works in the passive of an action card"):
        passive_card("t", rule)
    with pytest.raises(ValidationError, match="only works in the passive of an action card"):
        with_passive(fighter("Hero"), rule)


def test_consumables_cant_have_max_fires():
    rule = {"on": "hit", "max_fires": 1, "effects": [modify("damage", add=5)]}
    passive_card("fine", rule)
    with pytest.raises(ValidationError, match="fires only once"):
        passive_card("burn", rule, kind="consumable")


@pytest.mark.parametrize("card_id", ["parade_sabre", "survivor"])
def test_catalog_checks_weapon_types_in_passive_filters(shipped: CardsGame, card_id: str):
    data = shipped.model_dump()
    card = next(card for card in data["cards"] if card["id"] == card_id)
    card["passive"]["rules"] = [
        {"on": "damage_taken", "weapon_types": ["laser"], "effects": [modify("damage", add=1)]}
    ]
    with pytest.raises(ValidationError, match="unknown weapon_types laser"):
        CardsGame.model_validate(data)


# --- The shipped passives and max_fires ----------------------------------------------------


def shipped_weapon(settings: CardsGame, card_id: str, **fields: Any) -> WeaponCard:
    card = settings.card_by_id[card_id]
    return WeaponCard.model_validate(card.model_dump() | {"accuracy": 100} | fields)


def test_zeroed_in_adds_damage_up_to_five_times(shipped: CardsGame):
    rifle = shipped_weapon(shipped, "heirloom_rifle", cycle_time=0, max_loaded_ammo=0)
    shots = attacks(duel(fighter("Hero", (rifle,)), target(), rules=CombatRules(time_limit=8)))
    assert [shot.damage for shot in shots[:7]] == [24, 28, 32, 36, 40, 44, 44]
    # A miss ends all of it.
    unsure = shipped_weapon(shipped, "heirloom_rifle", accuracy=50, max_loaded_ammo=0)
    result = duel(fighter("Hero", (unsure,)), target(max_health=100_000))
    for before, after in itertools.pairwise(attacks(result)):
        if after.hit:
            assert after.damage == (min(before.damage + 4, 44) if before.hit else 24)


def test_hand_guard_raises_max_health(shipped: CardsGame):
    sabre = shipped_weapon(shipped, "parade_sabre")
    [started] = of_type(duel(fighter("Hero", (sabre,)), target()), CombatStarted)
    assert started.fighters[0].max_health == 120


def test_covering_fire_speeds_up_only_the_derringers_reload(shipped: CardsGame):
    derringer = shipped_weapon(shipped, "backup_derringer", cycle_time=5)
    other = weapon("other", cycle_time=0, max_loaded_ammo=1, reload_time=1)
    hero = fighter("Hero", (derringer, other))
    reloads = of_type(duel(hero, target()), Reloading)
    first = next(r for r in reloads if r.weapon == "backup_derringer")
    assert first.until - first.t == pytest.approx(4 * 0.85**4, abs=1e-3)
    assert {round(r.until - r.t, 6) for r in reloads if r.weapon == "other"} == {1}


def test_not_today_saves_once_and_adrenaline_rush_follows_crits(shipped: CardsGame):
    survivor = Combatant(name="Foe", character=shipped.character_by_id["survivor"])
    result = duel(fighter("Hero", (weapon(damage=500),)), survivor)
    assert [event.health for event in of_type(result, HealthSet)] == [1]
    assert result.winner == 0

    duelist = shipped.character_by_id["duelist"]
    hero = Combatant(name="Hero", character=duelist, action_cards=(weapon(max_loaded_ammo=0),))
    result = duel(hero, target(), rules=CombatRules(time_limit=60))
    crits = [shot.t for shot in attacks(result) if shot.crit]
    assert crits
    assert [event.t for event in of_type(result, RuleFired)] == crits


def test_thick_skull_blocks_one_critical_hit_and_is_kept(shipped: CardsGame):
    hero = fighter("Hero", (weapon(max_loaded_ammo=0),), crit_chance=100)
    foe = fighter("Foe", passives=(shipped_passive(shipped, "thick_skull"),))
    result = duel(hero, foe, rules=CombatRules(time_limit=3))
    assert [shot.blocked for shot in attacks(result)] == [True, False, False]
    assert result.burned["Foe"] == ()


# --- The dev command ---------------------------------------------------------------------


def test_parse_fighter_equips_like_auto_equip(shipped: CardsGame):
    hero = parse_fighter("gunslinger:rusty_revolver,fanning,resilience", "G", shipped)
    assert [card.id for card in hero.action_cards] == ["rusty_revolver"]
    assert [card.id for card in hero.passives] == ["fanning", "resilience"]
    with pytest.raises(ValueError, match="no character"):
        parse_fighter("wizard:", "W", shipped)
    with pytest.raises(ValueError, match="unknown cards: laser"):
        parse_fighter("gunslinger:laser", "G", shipped)
    with pytest.raises(ValueError, match="no room for: longbow"):
        parse_fighter("sharpshooter:longbow,longbow,longbow,longbow", "S", shipped)


def test_every_event_has_a_readable_line(shipped: CardsGame):
    smoke, resilience, unnamed = (
        shipped_passive(shipped, card) for card in ("smoke_bomb", "resilience", "unnamed")
    )
    hero = fighter("Hero", (weapon(accuracy=60, max_loaded_ammo=2),), (unnamed, smoke))
    foe = fighter("Foe", (weapon(damage=1),), (resilience,), max_health=30)
    result = duel(hero, foe, seed=2, rules=CombatRules(time_limit=60))
    types = {event.type for event in result.timeline}
    assert types >= {"attack", "cycling", "reloading", "reloaded", "rule_fired", "modifier_added"}
    assert types >= {"waiting", "idled"}
    for event in result.timeline:
        assert format_event(event, shipped.card_by_id)


def test_tgame_duel_prints_a_timeline_or_win_rates(
    tmp_path: Path,
    data_dir: Path,
    environ: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    for name, value in environ.items():
        monkeypatch.setenv(name, value)
    options = ["--config", str(tmp_path), "--data", str(data_dir)]
    args = [
        "demo/gunslinger:demo/rusty_revolver",
        "demo/sharpshooter:demo/hunting_rifle",
        *options,
    ]
    assert main([*args, "--seed", "1"]) == 0
    out = capsys.readouterr().out
    assert "Fight!" in out
    assert "Fight over" in out
    assert "(seed 1)" in out

    assert main([*args, "--seed", "1", "--runs", "50"]) == 0
    out = capsys.readouterr().out
    assert "50 duels:" in out
    assert "Gunslinger:" in out
    assert "Draws:" in out


def test_the_documented_duels_run_with_the_documented_cards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    docs = Path(__file__).parents[1] / "docs"
    collections = (docs / "collections.md").read_text(encoding="utf-8")
    combat = (docs / "combat.md").read_text(encoding="utf-8")
    cards = re.search(r"A small, complete one:\n\n```toml\n(.*?)```", collections, re.DOTALL)
    assert cards
    folder = tmp_path / "cards" / "collections" / "western"
    (folder / "images").mkdir(parents=True)
    (folder / "images" / "colt.png").touch()
    (folder / "collection.toml").write_text(cards[1], encoding="utf-8")
    monkeypatch.setenv("TGAME_FEATURES__CARDS__SETTINGS__COLLECTIONS", '["western"]')

    examples = re.findall(r"^> uv run tgame-duel (.+)\n((?:(?!```|>).*\n)+)", combat, re.MULTILINE)
    assert len(examples) == 2
    for args, shown in examples:
        assert main([*args.split(), "--config", str(tmp_path), "--data", str(tmp_path)]) == 0
        printed = capsys.readouterr().out.splitlines()
        lines = [line for line in shown.splitlines() if line.strip() not in ("", "...")]
        assert [line for line in lines if line not in printed] == []


# --- Step by step, and inputs from outside ---------------------------------------------------


def random_fighter(game: CardsGame, rng: random.Random, name: str) -> Combatant:
    character_id, loadout = random_loadout(game, rng)
    return build_fighter(game, character_id, loadout, name)


def step(combat: Combat, rng: random.Random, until: float) -> list[TimelineEvent]:
    """Advance to ``until`` in random steps, like a driver whose ticks come late."""
    until = round(until, 6)  # like combat time
    events: list[TimelineEvent] = []
    while combat.now < until and not combat.ended:
        combat.advance(min(combat.now + rng.choice([0, 0.001, 0.1, 0.5, 7]) * rng.random(), until))
        events += combat.take_events()
    return events


@pytest.mark.parametrize("seed", range(30))
def test_stepping_a_fight_gives_the_same_fight(shipped: CardsGame, seed: int):
    rng = random.Random(seed)
    sides = [[random_fighter(shipped, rng, f"{s}{n}") for n in range(2)] for s in "ab"]
    combat = Combat(sides, RULES, random.Random(seed))
    events = step(combat, rng, RULES.time_limit)
    assert combat.result() == simulate(sides, RULES, random.Random(seed))
    assert tuple(events) == combat.result().timeline, "every event is taken out once"


@pytest.mark.parametrize("seed", range(30))
def test_a_fight_with_joins_can_be_rebuilt(shipped: CardsGame, seed: int):
    rng = random.Random(seed)
    boss = fighter("Boss", (weapon(damage=30, max_loaded_ammo=0),), max_health=3000)
    sides = [[random_fighter(shipped, rng, "first")], [boss]]
    combat = Combat(sides, RULES, random.Random(seed))
    events: list[TimelineEvent] = []
    for number in range(6):
        if combat.ended:
            break
        combat.join(random_fighter(shipped, rng, f"late {number}"), 0)
        if number % 2:  # the others join in pairs, at the same moment
            events += step(combat, rng, combat.now + rng.random() * 2)
    assert combat.inputs
    events += step(combat, rng, RULES.time_limit)

    rebuilt = simulate(sides, RULES, random.Random(seed), combat.inputs)
    assert rebuilt == combat.result()
    assert tuple(events) == rebuilt.timeline


def test_a_running_fight_can_be_rebuilt_and_goes_on():
    sides = [[fighter("Hero", (weapon(accuracy=50),))], [target()]]
    combat = Combat(sides, RULES, random.Random(4))
    combat.advance(2.5)
    combat.join(fighter("Late", (weapon(accuracy=50),)), 0)
    combat.advance(6)

    again = Combat(sides, RULES, random.Random(4))
    again.replay(combat.inputs)
    again.advance(6)
    assert again.take_events() == combat.take_events()
    for fight in (combat, again):
        fight.advance(RULES.time_limit)
    assert again.result() == combat.result()


def test_time_only_goes_forward_and_stops_at_the_end():
    combat = Combat([[fighter("Hero", (weapon(damage=60),))], [fighter("Foe")]], RULES, _rng())
    combat.advance(1.5)
    assert (combat.now, combat.ended) == (1.5, False)
    combat.advance(1.5)  # paused: nothing happens
    with pytest.raises(ValueError, match="go back"):
        combat.advance(1)
    with pytest.raises(ValueError, match="still running"):
        combat.result()
    combat.advance(20)
    combat.advance(25)
    assert combat.ended
    assert combat.now == combat.result().duration == 2


def _rng() -> random.Random:
    return random.Random(1)


def test_a_late_fighter_takes_part_from_then_on():
    vest = passive_card(
        "vest",
        {"on": "combat_start", "effects": [{"type": "modify", "stat": "max_health", "add": 50}]},
    )
    boss = fighter("Boss", (weapon(damage=60, max_loaded_ammo=0),), max_health=10_000)
    combat = Combat([[fighter("Hero")], [boss]], RULES, _rng())
    combat.advance(1.5)
    combat.take_events()
    combat.join(fighter("Late", (weapon(),), (vest,)), 0)

    joined, fired, *_ = combat.take_events()
    assert isinstance(joined, FighterJoined)
    assert (joined.t, joined.fighter.id, joined.fighter.side) == (1.5, "Late", 0)
    assert joined.fighter.max_health == 150
    assert isinstance(fired, RuleFired)
    assert combat.inputs[0].t == 1.5

    combat.advance(RULES.time_limit)
    result = combat.result()
    assert attacks(result, "Late")[0].t == 2.5, "one action rate after joining"
    hits = [shot for shot in attacks(result, "Boss") if shot.target == "Late"]
    assert hits[0].target_health == 90, "joined with full health"
    assert result.winner == 1
    assert result.health["Late"] == 0


def test_combat_start_rules_of_the_others_dont_fire_again_for_a_late_fighter():
    fog = passive_card(
        "fog",
        {
            "on": "combat_start",
            "effects": [{"type": "modify", "stat": "accuracy", "multiply": 0, "target": "enemies"}],
        },
    )
    combat = Combat(
        [[fighter("Hero", (weapon(),))], [replace(target(), passives=(fog,))]], RULES, _rng()
    )
    combat.join(fighter("Late", (weapon(),), (fog,)), 0)
    combat.advance(1)
    events = combat.take_events()
    assert {e.fighter: e.hit for e in events if isinstance(e, Attack)} == {
        "Hero": False,
        "Late": True,
    }
    fogged = [(e.source, e.fighter) for e in events if isinstance(e, ModifierAdded)]
    assert fogged == [("Dummy", "Hero"), ("Late", "Dummy")]


@pytest.mark.parametrize("seed", range(10))
def test_a_late_fighter_is_last_in_the_initiative(seed: int):
    gun = (weapon(),)
    combat = Combat(
        [[fighter("A", gun)], [target(), fighter("B", gun)]], RULES, random.Random(seed)
    )
    combat.join(fighter("Late", gun), 0)
    combat.advance(1)
    shots = [e.fighter for e in combat.take_events() if isinstance(e, Attack)]
    assert shots[-1] == "Late"
    assert len(shots) == 3


def test_who_cant_join():
    combat = Combat([[fighter("Hero", (weapon(damage=100),))], [fighter("Foe")]], RULES, _rng())
    with pytest.raises(ValueError, match="already"):
        combat.join(fighter("Hero"), 1)
    with pytest.raises(ValueError, match="no side 2"):
        combat.join(fighter("Late"), 2)
    combat.advance(5)
    with pytest.raises(ValueError, match="over"):
        combat.join(fighter("Late"), 1)
    assert combat.inputs == []


def test_fighters_with_the_same_name_are_told_apart_by_id():
    burn = passive_card(
        "burn", {"on": "incoming_hit", "effects": [{"type": "block"}]}, kind="consumable"
    )
    a = replace(fighter("Bob", (weapon(damage=60),)), id="1")
    b = replace(fighter("Bob", (), (burn,)), id="2")
    result = duel(a, b)
    assert {(shot.fighter, shot.target) for shot in of_type(result, Attack)} == {("1", "2")}
    assert result.health == {"1": 100, "2": 0}
    assert result.burned == {"1": (), "2": ("burn",)}


@pytest.mark.parametrize("winner", [0, 1, None])
def test_the_rules_say_who_wins_at_the_time_limit(winner: int | None):
    rules = CombatRules(time_limit=5, time_limit_winner=winner)
    result = duel(fighter("Hero"), target(), rules=rules)
    assert result.winner == winner
    assert result.timeline[-1] == CombatEnded(t=5, winner=winner, reason="time_limit")


def test_the_time_limit_winner_doesnt_matter_for_a_fight_that_ends_before():
    rules = CombatRules(time_limit=5, time_limit_winner=1)
    assert duel(fighter("Hero", (weapon(damage=100),)), fighter("Foe"), rules=rules).winner == 0


def test_a_joining_fighter_in_the_printed_timeline():
    combat = Combat([[fighter("Hero")], [target()]], RULES, _rng())
    combat.take_events()
    combat.join(fighter("Late"), 1)
    assert format_event(combat.take_events()[0], {}) == "   0.00s  Late joins side 1"


# --- Heal and damage effects -------------------------------------------------------------


def rule(on: str, *effects: dict[str, Any], **fields: Any) -> dict[str, Any]:
    return {"on": on, "effects": list(effects)} | fields


def heal(amount: float, target: str = "self") -> dict[str, Any]:
    return {"type": "heal", "amount": amount, "target": target}


def harm(amount: float, target: str = "enemies") -> dict[str, Any]:
    return {"type": "damage", "amount": amount, "target": target}


def endless(**fields: Any) -> WeaponCard:
    return weapon(max_loaded_ammo=0, **fields)


def dead(result: CombatResult) -> list[str]:
    return [event.fighter for event in of_type(result, Died)]


def team_fight(*sides: list[Combatant], seed: int = 1) -> CombatResult:
    return simulate(sides, RULES, random.Random(seed))


def test_healing_stops_at_max_health():
    medic = passive_card("medic", rule("damage_taken", heal(25)))
    result = duel(fighter("Hero", (endless(damage=40),)), fighter("Foe", (), (medic,)))
    healed = [(e.t, e.amount, e.health) for e in of_type(result, Healed)]
    assert healed == [(1, 25, 85), (2, 25, 70), (3, 25, 55), (4, 25, 40)]
    assert dead(result) == ["Foe"]

    scratch = duel(fighter("Hero", (endless(damage=10),)), fighter("Foe", (), (medic,)))
    assert {(e.amount, e.health) for e in of_type(scratch, Healed)} == {(10, 100)}


def more_health(add: float, target: str = "self", **fields: Any) -> dict[str, Any]:
    return {"type": "modify", "stat": "max_health", "add": add, "target": target} | fields


def test_health_drops_with_the_max_health_when_a_modifier_runs_out():
    boost = passive_card("boost", rule("before_attack", more_health(50, duration=2.5), max_fires=1))
    medic = passive_card("medic", rule("after_attack", heal(500), max_fires=1))
    hero = fighter("Hero", (endless(damage=0),), (boost, medic))
    combat = Combat([[hero], [target()]], RULES, _rng())
    combat.advance(3.4)
    assert combat.health()["Hero"] == (150, 150)
    combat.take_events()
    combat.advance(3.5)
    assert combat.health()["Hero"] == (100, 100)
    ended, capped = combat.take_events()
    assert isinstance(ended, ModifierEnded)
    assert capped == HealthCapped(t=3.5, fighter="Hero", health=100)


def test_health_drops_with_the_max_health_when_stacks_are_reset():
    boost = passive_card(
        "boost",
        rule("before_attack", more_health(50, stack="boost"), heal(500), max_fires=1),
        rule("after_attack", {"type": "reset", "stack": "boost"}),
    )
    result = duel(fighter("Hero", (endless(damage=0),), (boost,)), target())
    assert [e.health for e in of_type(result, Healed)] == [150]
    assert of_type(result, HealthCapped) == [HealthCapped(t=1, fighter="Hero", health=100)]
    assert result.health["Hero"] == 100


def test_health_drops_when_the_max_health_is_lowered():
    curse = passive_card(
        "curse", rule("before_attack", more_health(-30, "enemies", duration=1), max_fires=1)
    )
    angry = passive_card("angry", rule("damage_taken", harm(1)))
    foe = fighter("Foe", (), (angry,))
    result = duel(fighter("Hero", (endless(damage=0, accuracy=0),), (curse,)), foe)
    assert of_type(result, HealthCapped) == [HealthCapped(t=1, fighter="Foe", health=70)]
    assert result.health["Foe"] == 70, "it doesn't come back when the modifier ends"
    assert of_type(result, DamageDealt) == [], "it is no damage"


def test_a_max_health_that_stays_above_the_health_changes_nothing():
    curse = passive_card("curse", rule("hit", more_health(-10, "enemies"), max_fires=1))
    result = duel(fighter("Hero", (endless(damage=40),), (curse,)), fighter("Foe"))
    assert of_type(result, HealthCapped) == []


def test_combat_start_decides_the_health_before_it_is_limited():
    curse = passive_card("curse", rule("combat_start", more_health(-30, "enemies")))
    boost = passive_card("boost", rule("combat_start", more_health(50)))
    for seed in range(4):  # whoever goes first
        result = duel(fighter("Hero", (), (curse,)), fighter("Foe", (), (boost,)), seed=seed)
        assert of_type(result, HealthCapped) == []
        assert result.health == {"Hero": 100, "Foe": 120}


def test_a_late_fighter_can_lower_the_max_health_of_the_others():
    curse = passive_card("curse", rule("combat_start", more_health(-30, "all")))
    combat = Combat([[fighter("Hero")], [fighter("Foe")]], RULES, _rng())
    combat.advance(1)
    combat.join(fighter("Late", (), (curse,)), 0)
    capped = [e for e in combat.take_events() if isinstance(e, HealthCapped)]
    assert [(e.fighter, e.health) for e in capped] == [("Hero", 70), ("Foe", 70)]
    assert combat.health()["Late"] == (70, 70)


def test_healing_allies_reaches_only_who_needs_it_and_lives():
    medic = passive_card("medic", rule("hit", heal(30, "allies")))
    hero = fighter("Hero", (endless(damage=1),), (medic,))
    team = [hero, fighter("Hurt"), fighter("Healthy"), fighter("Dead")]
    combat = Combat([team, [target()]], RULES, _rng())
    hurt, dead_one = combat.fighters[1], combat.fighters[3]
    hurt.health = 50
    dead_one.health, dead_one.alive = 0, False
    combat.advance(1)
    healed = [e for e in combat.take_events() if isinstance(e, Healed)]
    assert healed == [
        Healed(t=1, fighter="Hurt", source="Hero", card="medic", amount=30, health=80)
    ]
    assert dead_one.health == 0


def test_healing_can_save_from_death():
    phoenix = passive_card("phoenix", rule("lethal_damage", heal(20)), kind="consumable")
    result = duel(fighter("Hero", (endless(damage=60),)), fighter("Foe", (), (phoenix,)))
    assert [(e.t, e.health) for e in of_type(result, Healed)] == [(2, 20)]
    assert [e.t for e in of_type(result, Died)] == [3]


def test_a_damage_effect_hits_everybody_it_is_for_and_cant_be_blocked():
    bomb = passive_card("bomb", rule("hit", harm(30)))
    shield = passive_card("shield", rule("incoming_hit", {"type": "block"}, max_fires=1))
    hero = fighter("Hero", (endless(damage=0),), (bomb,))
    result = team_fight([hero], [fighter("A", (), ()), fighter("B", (), ())])
    first = [e for e in of_type(result, DamageDealt) if e.t == 1]
    assert [(e.fighter, e.source, e.damage, e.health) for e in first] == [
        ("A", "Hero", 30, 70),
        ("B", "Hero", 30, 70),
    ]
    assert dead(result) == ["A", "B"]
    assert result.winner == 0
    # The shield stops the shot and with it the "hit", but not damage without an attack.
    aura = passive_card("aura", rule("after_attack", harm(30)))
    blocked = duel(fighter("Hero", (endless(),), (aura,)), fighter("Foe", (), (shield,)))
    assert attacks(blocked)[0].blocked
    assert of_type(blocked, DamageDealt)[0].health == 70


def test_damage_effects_fire_the_rules_about_taken_damage():
    aura = passive_card("aura", rule("after_attack", harm(60)))
    hero = fighter("Hero", (endless(accuracy=0),), (aura,))
    any_damage = passive_card("any", rule("damage_taken", modify("accuracy", add=1)))
    of_rifles = passive_card("rifles", rule("damage_taken", heal(100), weapon_types=["rifle"]))
    lucky = passive_card(
        "lucky", rule("lethal_damage", {"type": "set_health", "health": 1}, max_fires=1)
    )
    result = duel(hero, fighter("Foe", (), (any_damage, of_rifles, lucky)))
    assert [(e.t, e.card) for e in of_type(result, RuleFired) if e.fighter == "Foe"] == [
        (1, "any"),
        (2, "lucky"),
    ]
    assert dead(result) == ["Foe"]


def test_hitting_back_doesnt_go_on_forever():
    thorns = passive_card("thorns", rule("damage_taken", harm(5)))
    hero = fighter("Hero", (endless(damage=10),), (thorns,), max_health=1000)
    foe = fighter("Foe", (), (thorns,), max_health=1000)
    combat = Combat([[hero], [foe]], RULES, _rng())
    combat.advance(1)
    dealt = [e for e in combat.take_events() if isinstance(e, DamageDealt)]
    assert [(e.source, e.fighter) for e in dealt] == [("Foe", "Hero")]


def test_a_chain_of_explosions_reaches_everybody_once():
    bomb = passive_card("bomb", rule("lethal_damage", harm(100, "allies")))
    team = [fighter(name, (), (bomb,)) for name in "ABCDE"]
    result = team_fight([fighter("Hero", (endless(damage=100),))], team)
    assert sorted(dead(result)) == list("ABCDE")
    assert len(of_type(result, RuleFired)) == 5
    assert result.duration == 1
    assert result.winner == 0


def test_who_takes_the_last_enemy_along_gets_a_draw():
    revenge = passive_card("revenge", rule("lethal_damage", harm(100)))
    result = duel(fighter("Hero", (endless(damage=100),)), fighter("Foe", (), (revenge,)))
    assert sorted(dead(result)) == ["Foe", "Hero"]
    assert result.timeline[-1] == CombatEnded(t=1, winner=None, reason="no_survivors")


def test_who_is_saved_after_taking_the_last_enemy_along_wins():
    revenge = passive_card("revenge", rule("lethal_damage", harm(100), heal(10)))
    result = duel(fighter("Hero", (endless(damage=100),)), fighter("Foe", (), (revenge,)))
    assert dead(result) == ["Hero"]
    assert result.winner == 1
    assert result.health == {"Hero": 0, "Foe": 10}


def test_everybody_hit_by_the_same_effect_is_hit_before_the_fight_ends():
    doom = passive_card("doom", rule("before_attack", harm(100, "all")))
    result = duel(fighter("Hero", (endless(),), (doom,)), fighter("Foe"))
    assert sorted(dead(result)) == ["Foe", "Hero"]
    assert attacks(result) == [], "killed before the shot"
    assert result.winner is None


def test_a_weapon_goes_on_when_its_target_dies_before_the_hit():
    unstable = passive_card("unstable", rule("incoming_hit", harm(100, "self")))
    hero = fighter("Hero", (endless(),))
    result = team_fight([hero], [fighter("A", (), (unstable,)), fighter("B", (), (unstable,))])
    assert [e.t for e in of_type(result, Died)] == [1, 2]
    assert [e.t for e in of_type(result, Cycling)] == [1]


def test_a_shot_still_lands_when_the_shooter_dies_before_it_does():
    quick = passive_card("quick", rule("incoming_hit", harm(100)))
    trophy = passive_card("trophy", rule("hit", heal(1)))
    hero = fighter("Hero", (endless(damage=30),), (trophy,))
    result = team_fight([hero, fighter("Friend", max_health=1000)], [fighter("Foe", (), (quick,))])
    assert dead(result) == ["Hero"]
    assert [shot.target_health for shot in attacks(result)] == [70]
    assert {e.card for e in of_type(result, RuleFired)} == {"quick"}, "the dead fire no rules"


def test_the_last_shot_of_a_dead_shooter_can_still_make_it_a_draw():
    quick = passive_card("quick", rule("incoming_hit", harm(100)))
    foe = fighter("Foe", (), (quick,))
    drawn = duel(fighter("Hero", (endless(damage=100),)), foe)
    assert dead(drawn) == ["Hero", "Foe"]
    assert drawn.timeline[-1] == CombatEnded(t=1, winner=None, reason="no_survivors")
    lost = duel(fighter("Hero", (endless(damage=99),)), foe)
    assert (lost.winner, lost.health["Foe"]) == (1, 1)


@pytest.mark.parametrize("effect", [heal(5), harm(5)])
def test_health_cant_change_before_the_fight(effect: dict[str, Any]):
    with pytest.raises(ValidationError, match="combat_start"):
        passive_card("early", rule("combat_start", effect))


@pytest.mark.parametrize("seed", range(40))
def test_wild_effects_never_break_a_fight(seed: int):
    rng = random.Random(seed)
    triggers = ["before_attack", "after_attack", "hit", "miss", "crit", "incoming_hit"]
    triggers += ["incoming_crit", "damage_taken", "lethal_damage"]

    def wild(name: str) -> Combatant:
        cards: list[RuleCard] = []
        for number in range(4):
            effects = [
                rng.choice([heal, harm])(
                    rng.choice([3, 20, 200]), rng.choice(["self", "allies", "enemies", "all"])
                )
                for _ in range(2)
            ]
            kind = rng.choice(["passive", "consumable"])
            cards.append(
                passive_card(f"{name}{number}", rule(rng.choice(triggers), *effects), kind=kind)
            )
        guns = (weapon(accuracy=70),)
        return fighter(name, guns, tuple(cards), crit_chance=30, max_health=300)

    sides = [[wild(f"{side}{i}") for i in range(4)] for side in "ab"]
    result = simulate(sides, RULES, random.Random(seed))
    assert [e for e in result.timeline if isinstance(e, CombatEnded)] == [result.timeline[-1]]
    died: set[str] = set()
    for event in result.timeline:
        if isinstance(event, Died):
            assert event.fighter not in died, "nobody dies twice"
            died.add(event.fighter)
        elif isinstance(event, RuleFired | Healed | DamageDealt):
            assert event.fighter not in died, "the dead do nothing and nothing happens to them"
        elif isinstance(event, Attack):
            assert event.target not in died
    assert died == {name for name, health in result.health.items() if health == 0}
    assert all(0 <= health <= 300 for health in result.health.values())
    assert all(len(cards) == len(set(cards)) for cards in result.burned.values())

    combat = Combat(sides, RULES, random.Random(seed))
    for t in range(1, 31):
        combat.advance(t)
    assert combat.result() == result


def test_heal_and_damage_in_the_printed_timeline():
    healed = Healed(t=1, fighter="A", source="B", card="x", amount=5, health=50)
    hurt = DamageDealt(t=1, fighter="A", source="B", card="x", damage=5, health=45)
    assert format_event(healed, {}) == "   1.00s  A: healed 5 to 50 by B's x"
    capped = HealthCapped(t=1, fighter="A", health=40)
    assert format_event(capped, {}) == "   1.00s  A: health limited to 40, their max health"
    assert format_event(hurt, {}) == "   1.00s  A: 5 damage, at 45, by B's x"


def test_a_side_with_only_support_left_has_lost():
    gun = (weapon(damage=60, accuracy=100, max_loaded_ammo=0),)
    helper = replace(fighter("Helper"), support=True)
    combat = Combat([[fighter("Foe", gun)], [fighter("Hero"), helper]], RULES, _rng())
    combat.advance(1000)
    result = combat.result()
    assert result.winner == 0
    assert "Hero" in {e.fighter for e in of_type(result, Died)}
    with pytest.raises(ValueError, match="only support"):
        Combat([[fighter("Foe", gun)], [helper]], RULES, _rng())
