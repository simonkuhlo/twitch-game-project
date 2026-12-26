"""Whom fighters attack: threat, preferences and the effect that changes them."""

import random
from collections import Counter
from collections.abc import Sequence
from typing import Any

import pytest
from pydantic import ValidationError

from tg_feature_cards.domain import Character, RuleCard, WeaponCard
from tg_feature_cards.domain.combat import (
    Attack,
    Candidate,
    Combat,
    Combatant,
    CombatResult,
    CombatRules,
    TargetingEnded,
    TargetingSet,
    simulate,
    target_weights,
)
from tg_feature_cards.domain.rules import PREFERENCES, Preference, Targeting
from tg_feature_cards.simulate import format_event

RULES = CombatRules(time_limit=400)


def gun(**fields: Any) -> WeaponCard:
    """Always hits, once per action, forever."""
    return WeaponCard.model_validate(
        {
            "id": "gun",
            "name": "Gun",
            "rarity": "common",
            "weapon_type": "rifle",
            "fire_mode": "single",
            "damage": 1,
            "accuracy": 100,
            "cycle_time": 0,
            "reload_time": 0,
            "max_loaded_ammo": 0,
            "crit_multiplier": 1,
        }
        | fields
    )


def passive(*rules: dict[str, Any]) -> RuleCard:
    return RuleCard.model_validate(
        {"id": "card", "name": "Card", "kind": "passive", "rarity": "common", "rules": rules}
    )


def fighter(
    name: str,
    *passives: RuleCard,
    weapons: tuple[WeaponCard, ...] = (),
    targeting: dict[str, Any] | None = None,
    **stats: float,
) -> Combatant:
    base = {"max_health": 10_000, "accuracy": 100, "crit_chance": 0, "action_rate": 1}
    character = Character.model_validate(
        {
            "id": "hero",
            "name": "Hero",
            "rarity": "common",
            "stats": base | stats,
            "slots": [{"id": "all", "name": "All", "amount": 10}],
            "targeting": targeting or {},
        }
    )
    return Combatant(name=name, character=character, action_cards=weapons, passives=passives)


def boss(*passives: RuleCard, damage: float = 1, **targeting: Any) -> Combatant:
    return fighter("Boss", *passives, weapons=(gun(damage=damage),), targeting=targeting)


def fight(team: Sequence[Combatant], enemy: Combatant, seed: int = 1) -> CombatResult:
    return simulate([team, [enemy]], RULES, random.Random(seed))


def targets_of(result: CombatResult, name: str = "Boss") -> list[str]:
    return [e.target for e in result.timeline if isinstance(e, Attack) and e.fighter == name]


def candidate(
    threat: float = 1, health: float = 1, damage: float = 0, last: bool = False
) -> Candidate:
    return Candidate(threat=threat, health=health, damage_dealt=damage, last_target=last)


# --- Weights ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("prefer", "weights"),
    [
        ("none", [5, 10, 5]),  # everybody: the same as nobody
        ("lowest_health", [1, 2, 5]),
        ("highest_health", [5, 2, 1]),
        ("last_target", [1, 10, 1]),
        ("most_damage", [1, 2, 5]),
    ],
)
def test_the_preferred_enemys_threat_is_multiplied(prefer: Preference, weights: list[float]):
    enemies = [
        candidate(health=1),
        candidate(threat=2, health=0.5, damage=10, last=True),
        candidate(health=0.2, damage=30),
    ]
    assert target_weights(enemies, Targeting(prefer=prefer, strength=5)) == weights


@pytest.mark.parametrize("prefer", PREFERENCES)
def test_enemies_who_are_alike_are_equally_likely(prefer: Preference):
    first, second = target_weights([candidate(), candidate()], Targeting(prefer=prefer))
    assert first == second > 0


def test_without_threat_somebody_is_still_attacked():
    nobody = Targeting(strength=1)
    assert target_weights([candidate(threat=0), candidate()], nobody) == [0, 1]
    assert target_weights([candidate(threat=0), candidate(threat=0)], nobody) == [1, 1]


# --- In a fight ------------------------------------------------------------------------


def test_attacks_are_spread_by_threat():
    team = [fighter("Tank", threat=3), fighter("A"), fighter("Hidden", threat=0)]
    hits = Counter(targets_of(fight(team, boss())))
    assert hits["Hidden"] == 0
    assert hits["Tank"] / hits.total() == pytest.approx(0.75, abs=0.08)


def test_a_taunt_draws_attacks_for_a_while():
    taunt = passive(
        {
            "on": "combat_start",
            "effects": [{"type": "modify", "stat": "threat", "multiply": 1e9, "duration": 50}],
        }
    )
    targets = targets_of(fight([fighter("A"), fighter("Tank", taunt)], boss()))
    assert set(targets[:49]) == {"Tank"}
    assert set(targets[50:]) == {"A", "Tank"}


def test_the_same_seed_gives_the_same_targets():
    team = [fighter("A"), fighter("B")]
    assert fight(team, boss(), seed=4) == fight(team, boss(), seed=4)
    assert targets_of(fight(team, boss(), seed=4)) != targets_of(fight(team, boss(), seed=5))


def test_a_character_can_stay_on_its_target_until_it_dies():
    team = [fighter(name, max_health=10) for name in "ABC"]
    targets = targets_of(fight(team, boss(prefer="last_target", strength=1e9)))
    assert len(targets) == 30
    assert [len(set(targets[i : i + 10])) for i in (0, 10, 20)] == [1, 1, 1]


def test_a_character_can_finish_off_the_weak():
    team = [fighter("Healthy"), fighter("Hurt")]
    combat = Combat([team, [boss(prefer="lowest_health", strength=1e9)]], RULES, random.Random(1))
    combat.fighters[1].health /= 2
    combat.advance(RULES.time_limit)
    assert set(targets_of(combat.result())) == {"Hurt"}


def test_a_character_can_go_for_who_hurt_them_the_most():
    team = [
        fighter("A", weapons=(gun(damage=1),), action_rate=0.5),
        fighter("B", weapons=(gun(damage=5),), action_rate=0.5),
    ]
    targets = targets_of(fight(team, boss(prefer="most_damage", strength=1e9)))
    assert set(targets) == {"B"}


def test_a_late_fighter_can_be_attacked_at_once():
    late = fighter("Late", threat=1e9)
    combat = Combat([[fighter("A")], [boss()]], RULES, random.Random(1))
    combat.advance(1.5)
    combat.join(late, 0)
    combat.advance(2)
    shots = [e.target for e in combat.take_events() if isinstance(e, Attack)]
    assert shots == ["A", "Late"]


def test_a_single_target_uses_no_randomness():
    # So duels go on as they always did with the same seed.
    rng, untouched = random.Random(1), random.Random(1)
    combat = Combat([[fighter("A")], [boss()]], RULES, rng)
    untouched.setstate(rng.getstate())
    attacker = combat.fighters[1]
    assert combat.pick_target(attacker) is combat.fighters[0]
    assert rng.getstate() == untouched.getstate()


# --- set_targeting ---------------------------------------------------------------------


def set_targeting(on: str, prefer: str, **fields: Any) -> dict[str, Any]:
    keys = {key: fields.pop(key) for key in ("health_below", "max_fires") if key in fields}
    return {"on": on, **keys, "effects": [{"type": "set_targeting", "prefer": prefer, **fields}]}


def test_targeting_can_change_during_a_fight():
    vengeful = passive(
        set_targeting("damage_taken", "most_damage", strength=1e9, health_below=50, max_fires=1)
    )
    team = [fighter("A"), fighter("B", weapons=(gun(damage=100),))]
    result = fight(team, boss(vengeful))
    change = next(e for e in result.timeline if isinstance(e, TargetingSet))
    assert (change.t, change.fighter, change.prefer, change.until) == (
        51,
        "Boss",
        "most_damage",
        None,
    )
    after = [
        e.target
        for e in result.timeline
        if isinstance(e, Attack) and e.fighter == "Boss" and e.t > change.t
    ]
    assert set(targets_of(result)[:50]) == {"A", "B"}
    assert set(after) == {"B"}


def test_the_newest_targeting_counts_and_gives_way_when_it_runs_out():
    card = passive(
        set_targeting("combat_start", "last_target", duration=20),
        set_targeting("combat_start", "lowest_health", duration=10),
    )
    combat = Combat([[fighter("A")], [boss(card)]], RULES, random.Random(1))
    active = combat.fighters[1].targeting
    assert active[-1].prefer == "lowest_health"
    combat.advance(10)
    assert [t.prefer for t in combat.fighters[1].targeting] == ["last_target"]
    combat.advance(20)
    assert combat.fighters[1].targeting == []
    ended = [e for e in combat.take_events() if isinstance(e, TargetingEnded)]
    assert [(e.t, e.prefer) for e in ended] == [(10, "lowest_health"), (20, "last_target")]


def test_the_same_effect_twice_ends_twice():
    again = passive(set_targeting("after_attack", "last_target", duration=1.5))
    combat = Combat([[fighter("A")], [boss(again)]], RULES, random.Random(1))
    combat.advance(2)
    assert len(combat.fighters[1].targeting) == 2
    combat.advance(2.5)
    assert len(combat.fighters[1].targeting) == 1


def test_a_lasting_targeting_replaces_those_before_it():
    card = passive(
        set_targeting("combat_start", "last_target", duration=5),
        set_targeting("combat_start", "none"),
    )
    combat = Combat([[fighter("A")], [boss(card)]], RULES, random.Random(1))
    combat.advance(10)
    assert [t.prefer for t in combat.fighters[1].targeting] == ["none"]
    assert not [e for e in combat.take_events() if isinstance(e, TargetingEnded)]


def test_targeting_in_the_printed_timeline():
    on = TargetingSet(t=1, fighter="Boss", card="x", prefer="last_target", strength=5, until=3)
    off = TargetingEnded(t=3, fighter="Boss", card="x", prefer="last_target")
    assert format_event(on, {}) == "   1.00s  Boss: prefers last_target x5 until 3.00s"
    assert format_event(off, {}) == "   3.00s  Boss: x last_target ended"


# --- Config ----------------------------------------------------------------------------


def test_a_character_without_targeting_settings_uses_the_defaults():
    character = fighter("A").character
    assert character.stats.threat == 1
    assert character.targeting == Targeting(prefer="none", strength=5)


@pytest.mark.parametrize(
    "targeting", [{"prefer": "the_streamer"}, {"prefer": "last_target", "strength": 0.5}]
)
def test_broken_targeting_is_refused(targeting: dict[str, Any]):
    with pytest.raises(ValidationError):
        fighter("A", targeting=targeting)


def test_threat_never_concerns_a_weapon():
    effect = {"type": "modify", "stat": "threat", "add": 1}
    with pytest.raises(ValidationError, match="can't filter weapons"):
        passive({"on": "hit", "effects": [effect | {"weapon_types": ["rifle"]}]})

    def loud(**fields: Any) -> WeaponCard:
        rules = [{"on": "hit", "effects": [effect | fields]}]
        return gun(passive={"name": "Loud", "rules": rules})

    with pytest.raises(ValidationError, match="any_weapon"):
        loud()
    assert loud(any_weapon=True)
