"""The combat engine: stats, weapon states, Use weapon, the character loop and traits."""

import itertools
import random
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pydantic import TypeAdapter, ValidationError

from tg_feature_cards import CardsSettings, feature
from tg_feature_cards.domain import Character, TraitCard, WeaponCard
from tg_feature_cards.domain.combat import (
    Attack,
    CardBurned,
    Combatant,
    CombatEnded,
    CombatResult,
    CombatRules,
    Died,
    HealthSet,
    Modifier,
    ModifierAdded,
    ModifierEnded,
    Reloaded,
    Reloading,
    TimelineEvent,
    TraitFired,
    combatant,
    evaluate,
    simulate,
)
from tg_feature_cards.domain.traits import TraitRule, WeaponFilter
from tg_feature_cards.simulate import format_event, main, parse_fighter
from tg_runtime import ConfigStore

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
            "action_type": "single",
            "damage": 10,
            "accuracy": 100,
            "cycle_time": 0.5,
            "reload_time": 2,
            "max_loaded_ammo": 3,
            "crit_multiplier": 2,
        }
        | fields
    )


def trait(card_id: str, *rules: dict[str, Any], kind: str = "trait") -> TraitCard:
    return TraitCard.model_validate(
        {"id": card_id, "name": card_id.title(), "kind": kind, "rarity": "common", "rules": rules}
    )


def fighter(
    name: str,
    weapons: tuple[WeaponCard, ...] = (),
    traits: tuple[TraitCard, ...] = (),
    **stats: float,
) -> Combatant:
    return Combatant(name=name, character=character(**stats), weapons=weapons, traits=traits)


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
def shipped(tmp_path: Path) -> CardsSettings:
    return feature.load(ConfigStore(tmp_path, environ={})).settings


def shipped_trait(settings: CardsSettings, card_id: str) -> TraitCard:
    card = settings.card_by_id[card_id]
    assert isinstance(card, TraitCard)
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
    revolver = weapon("revolver", weapon_type="revolver", action_type="double")
    rifle = weapon("rifle")
    only = WeaponFilter(weapon_types=("revolver",), action_types=("double",))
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


def test_the_first_living_enemy_is_the_target():
    gun = (weapon(damage=60, max_loaded_ammo=0),)
    result = simulate(
        [[fighter("Hero", gun, action_rate=0.5)], [target(max_health=100), fighter("Second")]],
        RULES,
        random.Random(1),
    )
    assert [shot.target for shot in attacks(result)] == ["Dummy", "Dummy", "Second", "Second"]
    assert result.winner == 0


def test_fights_need_two_sides_with_unique_names():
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
    cards = {"a": weapon("a"), "b": weapon("b"), "lucky": trait("lucky")}
    loadout = {"any": ["lucky", "b"], "weapons": ["a"], "gone": ["a"]}
    result = combatant("Hero", hero, loadout, cards)
    assert [card.id for card in result.weapons] == ["a", "b"]
    assert [card.id for card in result.traits] == ["lucky"]


def test_the_timeline_is_json_for_the_overlay():
    result = duel(fighter("Hero", (weapon(),)), target(max_health=20))
    data = result.model_dump(mode="json")
    assert data["timeline"][0]["type"] == "combat_started"
    restored = TypeAdapter(tuple[TimelineEvent, ...]).validate_python(data["timeline"])
    assert restored == result.timeline


# --- Trait building blocks ---------------------------------------------------------------


def test_burn_traits_fire_once_and_are_reported_as_used_up():
    lucky = trait(
        "lucky",
        {"on": "hit", "effects": [{"type": "modify", "stat": "damage", "add": 1}]},
        kind="burn_trait",
    )
    result = duel(fighter("Hero", (weapon(),), (lucky,)), target())
    assert len(of_type(result, TraitFired)) == 1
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
    result = duel(fighter("Hero", (revolver, rifle), (trait("t", rule),)), target())
    fired_at = [event.t for event in of_type(result, TraitFired)]
    revolver_at = [shot.t for shot in attacks(result) if shot.weapon == "revolver"]
    assert fired_at == revolver_at


def test_damage_taken_fires_for_the_target():
    hurt = trait(
        "hurt", {"on": "damage_taken", "effects": [{"type": "modify", "stat": "damage", "add": 1}]}
    )
    result = duel(fighter("Hero", (weapon(),)), fighter("Dummy", traits=(hurt,), max_health=50))
    assert [event.fighter for event in of_type(result, TraitFired)] == ["Dummy"] * 4


BLOCK = {"type": "block"}


@pytest.mark.parametrize(("trigger", "crit_chance"), [("incoming_hit", 0), ("incoming_crit", 100)])
def test_a_block_stops_one_hit_of_its_kind(trigger: str, crit_chance: float):
    armor = trait("armor", {"on": trigger, "effects": [BLOCK]}, kind="burn_trait")
    on_hit = trait("eager", {"on": "hit", "effects": [{"type": "set_health", "health": 1}]})
    on_miss = trait("sorry", {"on": "miss", "effects": [{"type": "set_health", "health": 1}]})
    hero = fighter("Hero", (weapon(),), (on_hit, on_miss), crit_chance=crit_chance)
    # Two copies: only one is used up per hit.
    result = duel(hero, fighter("Dummy", traits=(armor, armor), max_health=1000))
    shots = attacks(result)
    assert [shot.blocked for shot in shots[:3]] == [True, True, False]
    assert [shot.damage > 0 for shot in shots[:3]] == [False, False, True]
    assert shots[1].target_health == 1000
    assert [event.t for event in of_type(result, CardBurned)] == [shots[0].t, shots[1].t]
    # A blocked hit is neither a hit nor a miss for the attacker's traits.
    assert min(e.t for e in of_type(result, TraitFired) if e.fighter == "Hero") == shots[2].t


@pytest.mark.parametrize(("trigger", "crit_chance"), [("incoming_hit", 100), ("incoming_crit", 0)])
def test_a_block_ignores_the_other_kind_of_hit(trigger: str, crit_chance: float):
    armor = trait("armor", {"on": trigger, "effects": [BLOCK]}, kind="burn_trait")
    hero = fighter("Hero", (weapon(),), crit_chance=crit_chance)
    result = duel(hero, fighter("Dummy", traits=(armor,), max_health=50))
    assert not of_type(result, TraitFired)
    assert not any(shot.blocked for shot in attacks(result))


def test_a_block_does_not_use_up_lethal_damage_traits():
    armor = trait("armor", {"on": "incoming_hit", "effects": [BLOCK]}, kind="burn_trait")
    saved = trait(
        "saved",
        {"on": "lethal_damage", "effects": [{"type": "set_health", "health": 1}]},
        kind="burn_trait",
    )
    hero = fighter("Hero", (weapon(damage=500),))
    result = duel(hero, fighter("Dummy", traits=(armor, saved)))
    burned = [(event.card, event.t) for event in of_type(result, CardBurned)]
    assert burned == [("armor", 1.0), ("saved", 2.0)]


def test_health_below_waits_until_health_is_low():
    rush = trait(
        "rush",
        {
            "on": "damage_taken",
            "health_below": 30,
            "effects": [{"type": "modify", "stat": "action_rate", "multiply": 0.5}],
        },
        kind="burn_trait",
    )
    result = duel(fighter("Hero", (weapon(damage=35),)), fighter("Dummy", traits=(rush,)))
    # 100 -> 65 -> 30 (not below 30 %) -> dead: never fires.
    assert not of_type(result, TraitFired)
    result = duel(fighter("Hero", (weapon(damage=36),)), fighter("Dummy", traits=(rush,)))
    assert [event.t for event in of_type(result, TraitFired)] == [attacks(result)[1].t]


def test_a_stack_set_on_hit_and_reset_on_miss_only_speeds_up_reloads_after_a_hit():
    """The pattern of the Excited card."""
    excited = trait(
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
        TraitRule.model_validate({"on": "hit", "effects": [BLOCK]})
    with pytest.raises(ValidationError, match="`health_below` only works"):
        TraitRule.model_validate({"on": "incoming_hit", "health_below": 30, "effects": [BLOCK]})
    with pytest.raises(ValidationError, match="combat_start"):
        TraitRule.model_validate(
            {
                "on": "combat_start",
                "weapon_types": ["rifle"],
                "effects": [{"type": "set_health", "health": 1}],
            }
        )
    with pytest.raises(ValidationError, match="`add` or `multiply`"):
        TraitRule.model_validate({"on": "hit", "effects": [{"type": "modify", "stat": "damage"}]})
    with pytest.raises(ValidationError):
        TraitRule.model_validate({"on": "sneeze", "effects": [{"type": "set_health", "health": 1}]})


def test_catalog_checks_weapon_types_in_trait_filters(shipped: CardsSettings):
    raw = shipped.model_dump()
    raw["cards"] = [
        *raw["cards"],
        {
            "id": "bad",
            "name": "Bad",
            "kind": "trait",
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
        CardsSettings.model_validate(raw)


# --- The shipped example traits ----------------------------------------------------------


def test_quick_hand_makes_the_action_rate_faster(shipped: CardsSettings):
    quick = shipped_trait(shipped, "quick_hand")
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),), (quick,)), target())
    assert [shot.t for shot in attacks(result)[:3]] == [0.8, 1.6, 2.4]


def test_scoped_weapon_helps_rifles_and_slows_the_action_rate(shipped: CardsSettings):
    scoped = shipped_trait(shipped, "scoped_weapon")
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
    shipped: CardsSettings,
):
    fanning = shipped_trait(shipped, "fanning")
    revolver = weapon(
        "revolver", weapon_type="revolver", action_type="double", cycle_time=0.6, max_loaded_ammo=0
    )
    rifle = weapon("rifle", cycle_time=0.6, max_loaded_ammo=0)
    fanned = attacks(duel(fighter("Hero", (revolver,), (fanning,)), target()))
    plain = attacks(duel(fighter("Hero", (rifle,), (fanning,)), target()))

    # The wait after a revolver shot is halved (1.0 → 0.5), cycling too (0.6 → 0.3).
    assert [shot.t for shot in fanned[:3]] == [1.0, 1.5, 2.0]
    assert {shot.hit_chance for shot in fanned} == {70}
    assert [shot.t for shot in plain[:3]] == [1.0, 2.0, 3.0]
    assert {shot.hit_chance for shot in plain} == {100}


def test_unnamed_stacks_crit_chance_on_hits_and_resets_on_a_miss(shipped: CardsSettings):
    unnamed = shipped_trait(shipped, "unnamed")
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


def test_unnamed_stops_at_max_stacks(shipped: CardsSettings):
    unnamed = shipped_trait(shipped, "unnamed")
    result = duel(fighter("Hero", (weapon(max_loaded_ammo=0),), (unnamed,)), target())
    stacks = [event.stacks for event in of_type(result, ModifierAdded)]
    assert stacks[:12] == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 10]


def test_smoke_bomb_lowers_the_enemies_accuracy_for_3_seconds(shipped: CardsSettings):
    smoke = shipped_trait(shipped, "smoke_bomb")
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


def test_resilience_survives_one_killing_blow(shipped: CardsSettings):
    resilience = shipped_trait(shipped, "resilience")
    hero = fighter("Hero", (weapon(damage=60, max_loaded_ammo=0),))
    foe = fighter("Foe", traits=(resilience, resilience), max_health=100)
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


def test_resilience_burns_only_one_copy_per_killing_blow(shipped: CardsSettings):
    resilience = shipped_trait(shipped, "resilience")
    hero = fighter("Hero", (weapon(damage=60, max_loaded_ammo=0),), action_rate=1)
    foe = fighter("Foe", traits=(resilience, resilience), max_health=100)
    result = duel(hero, foe, rules=CombatRules(time_limit=2.5))
    assert result.burned["Foe"] == ("resilience",)
    assert result.health["Foe"] == 1
    assert result.winner is None


# --- The dev command ---------------------------------------------------------------------


def test_parse_fighter_equips_like_auto_equip(shipped: CardsSettings):
    hero = parse_fighter("gunslinger:rusty_revolver,fanning,resilience", "G", shipped)
    assert [card.id for card in hero.weapons] == ["rusty_revolver"]
    assert [card.id for card in hero.traits] == ["fanning", "resilience"]
    with pytest.raises(ValueError, match="no character"):
        parse_fighter("wizard:", "W", shipped)
    with pytest.raises(ValueError, match="unknown cards: laser"):
        parse_fighter("gunslinger:laser", "G", shipped)
    with pytest.raises(ValueError, match="no room for: longbow"):
        parse_fighter("sharpshooter:longbow,longbow,longbow,longbow", "S", shipped)


def test_every_event_has_a_readable_line(shipped: CardsSettings):
    smoke, resilience, unnamed = (
        shipped_trait(shipped, card) for card in ("smoke_bomb", "resilience", "unnamed")
    )
    hero = fighter("Hero", (weapon(accuracy=60, max_loaded_ammo=2),), (unnamed, smoke))
    foe = fighter("Foe", (weapon(damage=1),), (resilience,), max_health=30)
    result = duel(hero, foe, seed=2, rules=CombatRules(time_limit=60))
    types = {event.type for event in result.timeline}
    assert types >= {"attack", "reloading", "reloaded", "trait_fired", "modifier_added"}
    for event in result.timeline:
        assert format_event(event, shipped.card_by_id)


def test_tgame_duel_prints_a_timeline_or_win_rates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
):
    args = ["gunslinger:rusty_revolver", "sharpshooter:hunting_rifle", "--config", str(tmp_path)]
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
