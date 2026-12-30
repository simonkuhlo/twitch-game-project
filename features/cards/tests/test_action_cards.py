"""Action cards that are no weapons, and when a character can use a card."""

import random
from typing import Any

import pytest
from pydantic import ValidationError

from tg_feature_cards import CardsGame
from tg_feature_cards.combat_overlay.description import AttackHappened, CardUsed, CardView, Progress
from tg_feature_cards.combat_overlay.replay import replay_of
from tg_feature_cards.domain import AbilityCard, Character, WeaponCard
from tg_feature_cards.domain.balance import build_fighter
from tg_feature_cards.domain.combat import (
    ActionUsed,
    Attack,
    Combat,
    Combatant,
    CombatResult,
    CombatRules,
    Cycling,
    DamageDealt,
    Healed,
    Idled,
    ModifierAdded,
    Reloading,
    UsedUp,
    simulate,
)
from tg_feature_cards.duels.settings import ReplaySettings
from tg_feature_cards.simulate import format_event

HEAL: dict[str, Any] = {"type": "heal", "amount": 20}
HARM: dict[str, Any] = {"type": "damage", "amount": 5, "target": "enemies"}


def character(**stats: float) -> Character:
    base = {"max_health": 100, "accuracy": 100, "crit_chance": 0, "action_rate": 1.0}
    slots = [{"id": "all", "name": "All", "amount": 10}]
    return Character.model_validate(
        {"id": "hero", "name": "Hero", "rarity": "common", "stats": base | stats, "slots": slots}
    )


def ability(card_id: str, *effects: dict[str, Any], **fields: Any) -> AbilityCard:
    base = {"id": card_id, "name": card_id.title(), "kind": "action", "rarity": "common"}
    return AbilityCard.model_validate(base | {"cycle_time": 0.5, "effects": effects} | fields)


def weapon(card_id: str = "gun", **fields: Any) -> WeaponCard:
    base = {"id": card_id, "name": card_id.title(), "rarity": "common", "weapon_type": "rifle"}
    stats = {"fire_mode": "single", "damage": 10, "accuracy": 100, "cycle_time": 0.5}
    more = {"reload_time": 2, "max_loaded_ammo": 0, "crit_multiplier": 2}
    return WeaponCard.model_validate(base | stats | more | fields)


def fighter(name: str, *cards: WeaponCard | AbilityCard, **stats: float) -> Combatant:
    return Combatant(name=name, character=character(**stats), action_cards=cards)


def fight(hero: Combatant, foe: Combatant, *more: Combatant, limit: float = 10) -> CombatResult:
    """The hero, and ``more`` on their side, against the foe."""
    rules = CombatRules(time_limit=limit)
    return simulate([[hero, *more], [foe]], rules, random.Random(1))


def of_type[E](result: CombatResult, kind: type[E]) -> list[E]:
    return [event for event in result.timeline if isinstance(event, kind)]


def used(result: CombatResult, name: str = "Hero") -> list[tuple[float, str]]:
    """What the fighter did when, weapons included."""
    found: list[tuple[float, str]] = []
    for event in result.timeline:
        if isinstance(event, ActionUsed) and event.fighter == name:
            found.append((event.t, event.card))
        if isinstance(event, Attack) and event.fighter == name:
            found.append((event.t, event.weapon))
    return found


# --- Using a card -------------------------------------------------------------------------


def test_the_effects_happen_and_the_card_cools_down():
    bomb = ability("bomb", HARM, cycle_time=2.5)
    result = fight(fighter("Hero", bomb), fighter("Foe"), limit=7)
    assert used(result) == [(1, "bomb"), (4, "bomb"), (7, "bomb")]
    assert [(e.t, e.source, e.health) for e in of_type(result, DamageDealt)] == [
        (1, "Hero", 95),
        (4, "Hero", 90),
        (7, "Hero", 85),
    ]
    assert of_type(result, Cycling)[0].until == 3.5
    assert [e.t for e in of_type(result, Idled) if e.fighter == "Hero"] == [2, 3, 5, 6]


def test_the_first_ready_card_is_used_whatever_it_is():
    bomb = ability("bomb", HARM, cycle_time=1.5)
    result = fight(fighter("Hero", bomb, weapon()), fighter("Foe"), limit=4)
    assert used(result) == [(1, "bomb"), (2, "gun"), (3, "bomb"), (4, "gun")]


def test_an_action_card_can_end_the_fight():
    result = fight(fighter("Hero", ability("bomb", HARM)), fighter("Foe", max_health=10))
    assert (result.winner, result.duration) == (0, 2)
    suicide = ability("suicide", HARM | {"amount": 500, "target": "all"})
    result = fight(fighter("Hero", suicide), fighter("Foe"))
    assert (result.winner, result.duration) == (None, 1)


def test_its_modifiers_count_for_the_whole_fighter():
    cry = ability("cry", {"type": "modify", "stat": "damage", "add": 5}, max_uses=1)
    result = fight(fighter("Hero", cry, weapon()), fighter("Foe"), limit=3)
    assert [shot.damage for shot in of_type(result, Attack)] == [15, 15]
    assert of_type(result, ModifierAdded)[0].only_slot is None


def test_cycle_time_modifiers_without_a_filter_count_for_every_action_card():
    faster = {"type": "modify", "stat": "cycle_time", "multiply": 0.5}
    for only, until in (({}, 3), ({"weapon_types": ["rifle"]}, 5)):
        hurry = ability("hurry", faster | only, cycle_time=4)
        result = fight(fighter("Hero", hurry), fighter("Foe"))
        assert of_type(result, Cycling)[0].until == until


def test_the_passive_of_an_action_card_changes_only_that_card():
    slower = {"type": "modify", "stat": "cycle_time", "add": 1}
    passive = {"name": "Slow", "rules": [{"on": "combat_start", "effects": [slower]}]}
    slow, normal = ability("slow", HARM, passive=passive), ability("normal", HARM)
    cycles = of_type(fight(fighter("Hero", slow, normal), fighter("Foe")), Cycling)
    assert {(e.card, round(e.until - e.t, 3)) for e in cycles} == {("slow", 1.5), ("normal", 0.5)}


# --- When a card is ready -----------------------------------------------------------------


def test_health_below_skips_the_card_until_its_owner_is_hurt():
    rage = ability("rage", HARM, health_below=50)
    foe = fighter("Foe", weapon(damage=30), action_rate=2)
    result = fight(fighter("Hero", rage, weapon(damage=1)), foe, limit=5)
    # 70 health at 2 s, 40 at 4 s.
    assert [card for t, card in used(result) if t < 4] == ["gun"] * 3
    assert used(result)[-1] == (5, "rage")


@pytest.mark.parametrize("card", [ability("bomb", HARM, max_uses=2), weapon("bomb", max_uses=2)])
def test_max_uses_is_the_limit_for_one_fight(card: WeaponCard | AbilityCard):
    result = fight(fighter("Hero", card, weapon()), fighter("Foe"), limit=4)
    assert [name for _, name in used(result)] == ["bomb", "bomb", "gun", "gun"]
    assert [(e.t, e.card, e.slot) for e in of_type(result, UsedUp)] == [(2, "bomb", 0)]


def test_a_used_up_weapon_does_not_reload():
    last = weapon(max_loaded_ammo=1, max_uses=1)
    result = fight(fighter("Hero", last), fighter("Foe"))
    assert of_type(result, UsedUp)
    assert not of_type(result, Reloading)


def test_each_copy_has_its_own_uses():
    bomb = ability("bomb", HARM, max_uses=1)
    result = fight(fighter("Hero", bomb, bomb), fighter("Foe"))
    assert [e.slot for e in of_type(result, ActionUsed)] == [0, 1]


@pytest.mark.parametrize(
    "card", [ability("late", HARM, initial_cooldown=2.5), weapon("late", initial_cooldown=2.5)]
)
def test_the_initial_cooldown_delays_the_first_use(card: WeaponCard | AbilityCard):
    result = fight(fighter("Hero", card), fighter("Foe"), limit=4)
    assert [t for t, _ in used(result)] == [3, 4]
    first = of_type(result, Cycling)[0]
    assert (first.t, first.until) == (0, 2.5)


def test_the_initial_cooldown_starts_when_somebody_joins():
    late = ability("late", HARM, initial_cooldown=2.5)
    rules = CombatRules(time_limit=20)
    combat = Combat([[fighter("Foe")], [fighter("Other")]], rules, random.Random(1))
    combat.advance(5)
    combat.join(fighter("Hero", late), 0)
    combat.advance(20)
    assert used(combat.result())[0] == (8, "late")


def test_a_card_that_only_heals_waits_until_somebody_needs_it():
    medkit = ability("medkit", HEAL)
    unhurt = fight(fighter("Hero", medkit, weapon()), fighter("Foe"), limit=3)
    assert [card for _, card in used(unhurt)] == ["gun"] * 3
    foe = fighter("Foe", weapon(damage=30), action_rate=1.5)
    hurt = fight(fighter("Hero", medkit, weapon()), foe, limit=2)
    assert used(hurt) == [(1, "gun"), (2, "medkit")]
    assert [(e.t, e.amount, e.health) for e in of_type(hurt, Healed)] == [(2, 20, 90)]


def test_a_heal_with_another_effect_does_not_wait():
    medkit = ability("medkit", HEAL, HARM)
    assert used(fight(fighter("Hero", medkit), fighter("Foe"), limit=1)) == [(1, "medkit")]


def test_a_card_that_reaches_nobody_is_skipped():
    rally = ability("rally", {"type": "modify", "stat": "damage", "add": 5, "target": "allies"})
    hero = fighter("Hero", rally, weapon())
    assert used(fight(hero, fighter("Foe"), limit=1)) == [(1, "gun")]
    assert used(fight(hero, fighter("Foe"), fighter("Friend"), limit=1)) == [(1, "rally")]


# --- Cards that can't work ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "problem"),
    [
        ({"effects": []}, "at least 1 item"),
        ({"effects": [{"type": "block"}]}, "only works in a rule"),
        (
            {"effects": [{"type": "modify", "stat": "damage", "add": 1, "any_weapon": True}]},
            "only works in the passive of an action card",
        ),
        ({"max_uses": 0}, "greater than or equal to 1"),
        ({"damage": 5}, "Extra inputs"),
    ],
)
def test_impossible_action_cards_are_refused(fields: dict[str, Any], problem: str):
    with pytest.raises(ValidationError, match=problem):
        ability("bad", HARM, **fields)


@pytest.mark.parametrize(
    ("rule", "problem"),
    [
        ({"on": "hit", "effects": [HEAL]}, "only weapons attack"),
        (
            {
                "on": "damage_taken",
                "effects": [{"type": "modify", "stat": "damage", "add": 1}],
            },
            "only counts for weapons",
        ),
    ],
)
def test_its_passive_needs_any_weapon_for_what_only_weapons_do(rule: dict[str, Any], problem: str):
    with pytest.raises(ValidationError, match=problem):
        ability("bad", HARM, passive={"name": "P", "rules": [rule]})
    wide = [e | ({"any_weapon": True} if e["type"] == "modify" else {}) for e in rule["effects"]]
    rule = rule | {"effects": wide} | ({"any_weapon": True} if rule["on"] == "hit" else {})
    ability("good", HARM, passive={"name": "P", "rules": [rule]})


# --- Around the engine --------------------------------------------------------------------


def test_who_can_attack():
    assert fighter("A", weapon()).can_attack
    assert fighter("A", ability("bomb", HARM)).can_attack
    assert not fighter("A", ability("medkit", HEAL)).can_attack
    assert not fighter("A").can_attack


def test_action_cards_go_into_slots_in_order(demo_game: CardsGame):
    loadout = {"weapons": ["dynamite", "pocket_pistol", "field_dressing"]}
    built = build_fighter(demo_game, "gunslinger", loadout, "Hero")
    assert [card.id for card in built.action_cards] == loadout["weapons"]


def test_a_timeline_says_what_was_used(demo_game: CardsGame):
    loadout = {"weapons": ["field_dressing", "dynamite", "longbow"]}
    first, second = (build_fighter(demo_game, "gunslinger", loadout, n) for n in ("Ann", "Ben"))
    result = simulate([[first], [second]], demo_game.combat, random.Random(3))
    text = "\n".join(format_event(event, demo_game.card_by_id) for event in result.timeline)
    assert "uses Dynamite" in text
    assert "15 damage" in text
    assert "by Ann's Dynamite" in text
    assert "Short Fuse fires" in text
    assert "Field Dressing" in text


# --- What the overlay gets ------------------------------------------------------------------


def test_the_replay_shows_uses_cooldowns_and_the_last_use(demo_game: CardsGame):
    # Cards of the demo collection's character and rarities, with abilities of their own.
    hero = fighter("Hero", ability("bomb", HARM, initial_cooldown=1.5, max_uses=2), weapon())
    foe = fighter("Foe")
    result = fight(hero, foe, limit=5)
    assert used(result) == [(1, "gun"), (2, "bomb"), (3, "bomb"), (4, "gun"), (5, "gun")]
    known = {"bomb": "bomb.svg", "gun": "gun.svg", hero.character.id: "hero.svg"}
    game = demo_game.model_copy()
    images = {**known, foe.character.id: "foe.svg"}
    object.__setattr__(game, "image_of", lambda card: images[card.id])  # pyright: ignore
    shown = replay_of(result, [[hero], [foe]], game, ReplaySettings(intro_ms=0))

    events = [event for step in shown.steps for event in step.events]
    uses = [(e.t, e.name, e.card) for e in events if isinstance(e, CardUsed)]
    assert uses == [(2, "Bomb", "action:0"), (3, "Bomb", "action:0")]
    assert len([e for e in events if isinstance(e, AttackHappened)]) == 3, "a bomb is no attack"

    def bomb(time: float) -> CardView:
        view = [step.view for step in shown.steps if step.view.time <= time][-1]
        return (view.fighters["fighter:Hero"].cards or {})["action:0"]

    assert bomb(0).cycling == Progress(since=0, until=1.5)
    assert bomb(1.5).cycling is None
    assert [bomb(t).used_up for t in (2, 3)] == [False, True]
