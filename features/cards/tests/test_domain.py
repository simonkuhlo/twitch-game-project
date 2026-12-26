"""The rules without any IO: catalog validation, pack rolls, loadouts."""

import random
from collections import Counter
from typing import Any

import pytest
from pydantic import ValidationError

from tg_feature_cards.domain import (
    Catalog,
    Character,
    Loadout,
    RuleCard,
    WeaponCard,
    auto_equip,
    clean_loadout,
    loadout_problems,
    roll_pack,
)


def weapon(card_id: str, rarity: str = "common", **fields: Any) -> dict[str, Any]:
    return {
        "id": card_id,
        "name": card_id.title(),
        "kind": "weapon",
        "rarity": rarity,
        "weapon_type": "rifle",
        "fire_mode": "single",
        "damage": 10,
        "accuracy": 80,
        "cycle_time": 1,
        "reload_time": 2,
        "max_loaded_ammo": 5,
        "crit_multiplier": 2,
    } | fields


def passive(card_id: str, rarity: str = "common", kind: str = "passive", **fields: Any):
    return {"id": card_id, "name": card_id.title(), "kind": kind, "rarity": rarity} | fields


def character(card_id: str, rarity: str = "rare", **fields: Any) -> dict[str, Any]:
    return {
        "id": card_id,
        "name": card_id.title(),
        "kind": "character",
        "rarity": rarity,
        "stats": {"max_health": 100, "accuracy": 80, "crit_chance": 10, "action_rate": 1},
        "slots": [
            {"id": "weapons", "name": "Weapons", "amount": 2, "kinds": ["weapon"]},
            {"id": "passives", "name": "Passives", "amount": 1, "kinds": ["passive"]},
            {"id": "any", "name": "Any", "amount": 1},
        ],
    } | fields


CHARACTERS = [character("hero"), character("villain")]


def catalog(**overrides: Any) -> Catalog:
    """A small catalog. ``cards`` overrides get the two characters added unless they list
    a character themselves."""
    if "cards" in overrides and not any(c["kind"] == "character" for c in overrides["cards"]):
        overrides["cards"] = [*overrides["cards"], *CHARACTERS]
    raw: dict[str, Any] = {
        "rarities": {
            "common": {"name": "Common", "color": "#AAAAAA"},
            "rare": {"name": "Rare", "color": "#0000FF"},
        },
        "weapon_types": ["rifle"],
        "fire_modes": ["single"],
        "cards": [
            weapon("stick"),
            weapon("stone", weight=3),
            weapon("gem", "rare"),
            passive("lucky"),
            passive("phoenix", "rare", kind="consumable"),
            *CHARACTERS,
        ],
        "default_character": "hero",
        "packs": [
            {
                "id": "basic",
                "name": "Basic",
                "amounts": {1: 1},
                "rarities": {"common": 3, "rare": 1},
            },
            {
                "id": "weapons",
                "name": "Weapons",
                "amounts": {"2": 1},  # keys come from TOML as strings
                "kinds": ["weapon"],
                "rarities": {"common": 1},
            },
        ],
    }
    return Catalog.model_validate(raw | overrides)


# --- Catalog -------------------------------------------------------------------------


def test_cards_are_parsed_by_kind():
    cards = catalog().card_by_id
    assert isinstance(cards["stick"], WeaponCard)
    assert isinstance(cards["lucky"], RuleCard)
    assert cards["phoenix"].kind == "consumable"
    assert isinstance(cards["hero"], Character)


def test_characters_are_the_character_cards():
    c = catalog()
    assert [character.id for character in c.characters] == ["hero", "villain"]
    assert c.character_by_id["villain"] is c.card_by_id["villain"]


def test_the_default_character_is_always_playable_others_when_owned():
    c = catalog()
    assert c.can_play("hero", {})
    assert not c.can_play("villain", {})
    assert c.can_play("villain", {"villain": 1})
    assert not c.can_play("stick", {"stick": 1})  # not a character
    assert not c.can_play("removed", {"removed": 1})
    assert [x.id for x in c.playable({})] == ["hero"]
    assert [x.id for x in c.playable({"villain": 2})] == ["hero", "villain"]


def test_the_active_character_falls_back_to_the_default_while_not_owned():
    c = catalog()
    assert c.active_character(None, {}).id == "hero"
    assert c.active_character("villain", {}).id == "hero"
    assert c.active_character("villain", {"villain": 1}).id == "villain"
    assert c.active_character("removed_from_config", {"removed_from_config": 1}).id == "hero"


def test_unknown_or_default_character_falls_back_to_the_default():
    c = catalog()
    assert c.character(None).id == "hero"
    assert c.character("removed_from_config").id == "hero"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"cards": [weapon("x", "nope")]}, "card 'x' has unknown rarity 'nope'"),
        ({"cards": [weapon("x"), weapon("x")]}, "card ids must be unique: x"),
        ({"cards": [weapon("x", weapon_type="laser")]}, "unknown weapon_type 'laser'"),
        ({"cards": [weapon("x", fire_mode="burst")]}, "unknown fire_mode 'burst'"),
        ({"cards": [passive("x", kind="spell")]}, "does not match any of the expected tags"),
        ({"cards": [weapon("x", accuracy=120)]}, "less than or equal to 100"),
        ({"default_character": "nobody"}, "default_character 'nobody' is not a character card"),
        ({"default_character": "stick"}, "default_character 'stick' is not a character card"),
        ({"cards": [character("hero", size=2)]}, "Extra inputs are not permitted"),
        (
            {
                "cards": [
                    character(
                        "hero",
                        slots=[{"id": "s", "name": "S", "amount": 1, "kinds": ["character"]}],
                    )
                ]
            },
            "Input should be 'weapon', 'action', 'passive' or 'consumable'",
        ),
        (
            {"cards": [character("hero", slots=[{"id": "s", "name": "S", "amount": 1}] * 2)]},
            "character 'hero': slot ids must be unique",
        ),
        (
            {"packs": [{"id": "p", "name": "P", "amounts": {1: 1}, "rarities": {"epic": 1}}]},
            "pack 'p' has unknown rarity 'epic'",
        ),
        (
            {
                "packs": [
                    {
                        "id": "p",
                        "name": "P",
                        "amounts": {1: 1},
                        "rarities": {"common": 1},
                        "cards": ["nope"],
                    }
                ]
            },
            "pack 'p' lists unknown cards: nope",
        ),
        (
            # Rare has a weight, but no consumable is common: the roll could find nothing.
            {
                "packs": [
                    {
                        "id": "p",
                        "name": "P",
                        "amounts": {1: 1},
                        "kinds": ["consumable"],
                        "rarities": {"common": 1, "rare": 1},
                    }
                ]
            },
            "gives rarity 'common' \\(weight 1\\), but none of its cards",
        ),
        (
            {"packs": [{"id": "p", "name": "P", "amounts": {0: 1}, "rarities": {"common": 1}}]},
            "card counts must be at least 1",
        ),
        (
            {"packs": [{"id": "p", "name": "P", "amounts": {1: 0}, "rarities": {"common": 1}}]},
            "at least one card count needs a weight above 0",
        ),
        (
            {"packs": [{"id": "p", "name": "P", "amounts": {1: 1}, "rarities": {"common": 0}}]},
            "at least one rarity needs a weight above 0",
        ),
    ],
)
def test_inconsistent_catalogs_are_rejected(overrides: dict[str, Any], message: str):
    with pytest.raises(ValidationError, match=message):
        catalog(**overrides)


def test_starter_cards_must_reference_known_cards_and_positive_counts():
    with pytest.raises(ValidationError, match="starter_cards contains unknown card 'nope'"):
        catalog(starter_cards={"nope": 1})
    with pytest.raises(ValidationError, match="must be at least 1"):
        catalog(starter_cards={"stick": 0})

    c = catalog(starter_cards={"stick": 2, "lucky": 1})
    assert c.starter_cards == {"stick": 2, "lucky": 1}


# --- Pack rolls ----------------------------------------------------------------------


def test_roll_is_deterministic_with_a_seed():
    c = catalog()
    pack = c.pack_by_id["basic"]
    a, b = random.Random(42), random.Random(42)
    assert [roll_pack(pack, c.cards, a) for _ in range(50)] == [
        roll_pack(pack, c.cards, b) for _ in range(50)
    ]


def test_roll_follows_amount_rarity_and_card_weights():
    c = catalog(
        packs=[
            {
                "id": "p",
                "name": "P",
                "amounts": {1: 1, 3: 1},
                "kinds": ["weapon"],
                "rarities": {"common": 3, "rare": 1},
            }
        ]
    )
    pack = c.pack_by_id["p"]
    rng = random.Random(1234)
    sizes: Counter[int] = Counter()
    cards: Counter[str] = Counter()
    for _ in range(10_000):
        pulled = roll_pack(pack, c.cards, rng)
        sizes[len(pulled)] += 1
        cards.update(card.id for card in pulled)
    total = cards.total()

    assert sizes[1] / 10_000 == pytest.approx(0.5, abs=0.02)
    assert set(sizes) == {1, 3}
    # Rarity: common 3/4, rare 1/4. Within the common weapons: stick 1/4, stone 3/4.
    assert cards["gem"] / total == pytest.approx(0.25, abs=0.015)
    assert cards["stick"] / total == pytest.approx(0.75 * 0.25, abs=0.015)
    assert cards["stone"] / total == pytest.approx(0.75 * 0.75, abs=0.015)


def test_whitelist_by_card_and_kind():
    c = catalog(
        packs=[
            {
                "id": "p",
                "name": "P",
                "amounts": {1: 1},
                "cards": ["gem"],
                "kinds": ["passive"],
                "rarities": {"common": 1, "rare": 1},
            }
        ]
    )
    pack = c.pack_by_id["p"]
    rng = random.Random(5)
    seen = {card.id for _ in range(500) for card in roll_pack(pack, c.cards, rng)}
    assert seen == {"gem", "lucky"}  # the listed card, plus every passive; no other weapons


def test_empty_whitelist_allows_every_card():
    c = catalog()
    rng = random.Random(5)
    seen = {card.id for _ in range(2000) for card in roll_pack(c.pack_by_id["basic"], c.cards, rng)}
    assert seen == set(c.card_by_id)  # characters included


def test_a_pack_can_drop_only_characters():
    c = catalog(
        packs=[
            {
                "id": "p",
                "name": "P",
                "amounts": {1: 1},
                "kinds": ["character"],
                "rarities": {"rare": 1},
            }
        ]
    )
    rng = random.Random(5)
    seen = {card.id for _ in range(200) for card in roll_pack(c.pack_by_id["p"], c.cards, rng)}
    assert seen == {"hero", "villain"}


# --- Loadouts ------------------------------------------------------------------------


def test_auto_equip_fills_the_first_matching_group_with_room():
    c = catalog()
    hero = c.character("hero")
    loadout: Loadout = {}
    new = [c.card_by_id[i] for i in ("stick", "stone", "gem", "lucky", "phoenix")]
    owned: dict[str, int] = dict.fromkeys(("stick", "stone", "gem", "lucky", "phoenix"), 1)

    added = auto_equip(hero, loadout, owned, new, c.card_by_id)

    # Two weapon slots; the third weapon goes to the universal slot; the consumable has
    # no free slot left (passives only takes passives, universal is full).
    assert loadout == {"weapons": ["stick", "stone"], "passives": ["lucky"], "any": ["gem"]}
    assert added == [
        ("weapons", "stick"),
        ("weapons", "stone"),
        ("any", "gem"),
        ("passives", "lucky"),
    ]


def test_auto_equip_never_equips_characters():
    c = catalog()
    loadout: Loadout = {}
    added = auto_equip(
        c.character("hero"), loadout, {"villain": 1}, [c.card_by_id["villain"]], c.card_by_id
    )
    assert added == []
    assert loadout == {}


def test_characters_dont_go_into_slots():
    c = catalog()
    hero = c.character("hero")
    loadout = {"any": ["villain"]}
    assert clean_loadout(hero, loadout, c.card_by_id) == {"weapons": [], "passives": [], "any": []}
    assert loadout_problems(hero, loadout, {"villain": 1}, c.card_by_id) == [
        "Villain can't go into Any."
    ]


def test_auto_equip_respects_card_size():
    c = catalog(cards=[weapon("cannon", size=2), weapon("stick")], packs=[])
    hero = c.character("hero")
    loadout: Loadout = {"weapons": ["stick"]}

    auto_equip(hero, loadout, {"cannon": 1, "stick": 1}, [c.card_by_id["cannon"]], c.card_by_id)

    # The cannon needs two slots: "weapons" has one left, "any" has only one. It stays out.
    assert loadout == {"weapons": ["stick"], "passives": [], "any": []}

    loadout = {}
    auto_equip(hero, loadout, {"cannon": 1}, [c.card_by_id["cannon"]], c.card_by_id)
    assert loadout == {"weapons": ["cannon"]}


def test_auto_equip_uses_each_owned_copy_once():
    c = catalog()
    hero = c.character("hero")
    stick = c.card_by_id["stick"]
    loadout: Loadout = {"weapons": ["stick"]}

    # Owns one stick, already equipped: a second pull of it is a second copy (owned = 2).
    auto_equip(hero, loadout, {"stick": 2}, [stick], c.card_by_id)
    assert loadout["weapons"] == ["stick", "stick"]
    # A stick that isn't a new copy (owned still 2) is not equipped a third time.
    auto_equip(hero, loadout, {"stick": 2}, [stick], c.card_by_id)
    assert loadout["weapons"] == ["stick", "stick"]


def test_clean_loadout_drops_what_the_config_no_longer_allows():
    c = catalog()
    hero = c.character("hero")
    stored = {
        "weapons": ["stick", "removed_card", "lucky", "stone", "gem"],  # passive, then too many
        "old_group": ["stick"],
    }
    assert clean_loadout(hero, stored, c.card_by_id) == {
        "weapons": ["stick", "stone"],
        "passives": [],
        "any": [],
    }


def test_a_loadout_within_the_rules_has_no_problems():
    c = catalog()
    owned = {"stick": 2, "lucky": 1, "phoenix": 1}
    loadout = {"weapons": ["stick", "stick"], "passives": ["lucky"], "any": ["phoenix"]}
    assert loadout_problems(c.character("hero"), loadout, owned, c.card_by_id) == []


@pytest.mark.parametrize(
    ("loadout", "owned", "problem"),
    [
        ({"weapons": ["lucky"]}, {"lucky": 1}, "Lucky can't go into Weapons."),
        (
            {"weapons": ["stick", "stone", "gem"]},
            {"stick": 1, "stone": 1, "gem": 1},
            "Weapons holds 2, but the cards need 3.",
        ),
        ({"weapons": ["stick", "stick"]}, {"stick": 1}, "Stick: 2 equipped, but you own 1."),
        ({"weapons": ["stick"]}, {}, "Stick: 1 equipped, but you own 0."),
        ({"weapons": ["nothing"]}, {}, "There is no card 'nothing'."),
        ({"pockets": []}, {}, "Hero has no slot group 'pockets'."),
    ],
)
def test_loadout_problems_name_the_broken_rule(
    loadout: Loadout, owned: dict[str, int], problem: str
):
    c = catalog()
    assert loadout_problems(c.character("hero"), loadout, owned, c.card_by_id) == [problem]


def test_copies_count_across_slot_groups():
    c = catalog()
    loadout = {"weapons": ["stick"], "any": ["stick"]}
    problems = loadout_problems(c.character("hero"), loadout, {"stick": 1}, c.card_by_id)
    assert problems == ["Stick: 2 equipped, but you own 1."]


# --- Restricted cards and bosses -------------------------------------------------------

RESTRICTED: dict[str, Any] = {
    "rarities": {
        "common": {"name": "Common", "color": "#AAAAAA"},
        "rare": {"name": "Rare", "color": "#0000FF"},
        "relic": {"name": "Relic", "color": "#FF0000", "availability": "unobtainable"},
    },
    "cards": [
        weapon("stick"),
        weapon("cup", availability="trophy"),
        weapon("claw", "relic"),
        weapon("shard", "relic", availability="normal"),
        character("hero"),
        character("statue", availability="trophy"),
        character("dragon", kind="boss"),
    ],
}


def test_a_card_can_differ_from_its_rarity():
    c = catalog(**RESTRICTED)
    availability = {card.id: c.availability(card) for card in c.cards}
    assert availability["claw"] == "unobtainable"
    assert availability["shard"] == "normal"
    assert set(c.usable_by_id) == {"stick", "shard", "hero", "dragon"}


def test_packs_never_give_unobtainable_cards():
    pack = {
        "id": "all",
        "name": "All",
        "amounts": {1: 1},
        "rarities": {"common": 1, "relic": 1},
        "cards": ["cup", "claw", "shard"],
    }
    c = catalog(**RESTRICTED, packs=[pack])
    rng = random.Random(1)
    pulled = {c.roll(c.packs[0], rng)[0].id for _ in range(200)}
    assert pulled == {"cup", "shard"}, "trophies can be pulled"


def test_a_rarity_with_only_unobtainable_cards_cant_be_in_a_pack():
    pack = {"id": "bad", "name": "Bad", "amounts": {1: 1}, "rarities": {"relic": 1}}
    with pytest.raises(ValidationError, match="all its cards of that rarity are unobtainable"):
        catalog(**RESTRICTED, packs=[pack | {"cards": ["claw"]}])


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"default_character": "statue"}, "'statue' is trophy, so nobody can play it"),
        ({"default_character": "dragon"}, "'dragon' is not a character card"),
        ({"starter_cards": {"claw": 1}}, "contains 'claw', which is unobtainable"),
    ],
)
def test_what_players_start_with_must_be_for_them(change: dict[str, Any], message: str):
    with pytest.raises(ValidationError, match=message):
        catalog(**RESTRICTED | {"packs": []} | change)


def test_trophies_can_be_starter_cards():
    assert catalog(**RESTRICTED, packs=[], starter_cards={"cup": 1}).starter_cards == {"cup": 1}


def test_bosses_and_trophies_cant_be_played():
    c = catalog(**RESTRICTED, packs=[])
    owned = {"statue": 1, "dragon": 1}
    assert [x.id for x in c.playable(owned)] == ["hero"]
    assert c.active_character("statue", owned).id == "hero"
    assert c.active_character("dragon", owned).id == "hero"
    assert [x.id for x in c.characters] == ["hero", "statue"]
    assert [x.id for x in c.bosses] == ["dragon"]
    assert [x.id for x in c.fighters] == ["hero", "statue", "dragon"]


def test_restricted_cards_dont_count_in_players_loadouts():
    c = catalog(**RESTRICTED, packs=[])
    hero = c.character_by_id["hero"]
    loadout = {"weapons": ["cup", "stick"]}
    owned = {"cup": 1, "stick": 1}
    assert c.player_loadout(hero, loadout)["weapons"] == ["stick"]
    assert c.player_loadout_problems(hero, loadout, owned) == ["Cup can't be equipped by players."]
    assert c.player_loadout_problems(hero, {"weapons": ["stick"]}, owned) == []
    new = [c.card_by_id["cup"], c.card_by_id["stick"]]
    assert c.equip_new(hero, {}, owned, new) == [("weapons", "stick")]
    assert loadout_problems(hero, loadout, None, c.card_by_id) == [], "but in other fights"
