"""How fights are described for the combat overlay, whatever kind of fight it is."""

from pathlib import Path
from typing import Any

import pytest

import tg_feature_cards
from tg_contracts import OverlayUpdated
from tg_feature_cards import CardsGame, CardsSettings, feature
from tg_feature_cards.combat_overlay.description import (
    AttackHappened,
    CardView,
    FighterView,
    FightEvent,
    FightView,
    Progress,
    SpriteView,
    describe_event,
    key_of,
)
from tg_feature_cards.combat_overlay.show import FightShow
from tg_feature_cards.combat_overlay.sprites import (
    SpriteSettings,
    held_image,
    held_images,
    sprite_of,
)
from tg_feature_cards.domain import AbilityCard, Character, WeaponCard
from tg_feature_cards.domain.cards import Sprite
from tg_feature_cards.domain.combat import (
    Attack,
    Combatant,
    DamageDealt,
    Died,
    Healed,
    HealthCapped,
    HealthSet,
    Idled,
    TimelineEvent,
)
from tg_runtime import ConfigStore, FeatureContext, InMemoryBus, Stopwatch


def fight(*fighters: FighterView, **more: Any) -> FightView:
    shown = {key_of(fighter.name): fighter for fighter in fighters}
    return FightView(view="any", phase="fight", headline="Go!", time=0, fighters=shown, **more)


def fighter(name: str, side: int = 0, **more: Any) -> FighterView:
    return FighterView(name=name, image="a.svg", side=side, **more)


@pytest.fixture
def ctx(tmp_path: Path, data_dir: Path) -> FeatureContext[CardsSettings]:
    loaded = feature.load(ConfigStore(tmp_path / "config", environ={}), data_dir=data_dir)
    return FeatureContext(loaded, InMemoryBus(), data_dir=data_dir)


async def test_a_fight_nobody_saw_begin_is_shown_as_it_is_by_then(
    ctx: FeatureContext[CardsSettings],
):
    overlay = ctx.overlay("combat")
    show = FightShow(ctx, Stopwatch(), fight(fighter("ann", health=9)))
    await show.update(fight(fighter("ann", health=5), fighter("bob", side=1)))
    assert overlay.state == {}, "it doesn't have the stage"
    await show.enter()
    fighters = overlay.state["fighters"]
    assert isinstance(fighters, dict)
    assert list(fighters) == ["fighter:ann", "fighter:bob"]
    assert fighters["fighter:bob"] == {
        "name": "bob",
        "image": "a.svg",
        "side": 1,
        "role": "fighter",
    }, "what is unknown is left out"
    await show.leave()
    assert overlay.state == {}
    await show.update(fight())
    assert overlay.state == {}


async def test_only_what_changes_is_sent(ctx: FeatureContext[CardsSettings]):
    sent: list[OverlayUpdated] = []

    async def record(event: OverlayUpdated) -> None:
        sent.append(event)

    ctx.subscribe(OverlayUpdated, record)
    loading = CardView(
        name="Gun",
        kind="weapon",
        place="action",
        image="g.svg",
        color="#fff",
        cycling=Progress(since=0, until=2),
    )
    ann, bob = fighter("ann", health=9, cards={"0": loading}), fighter("bob")
    show = FightShow(ctx, Stopwatch(), fight(ann, bob, until=5))
    await show.enter()
    await show.update(fight(ann, bob, until=5).model_copy(update={"time": 3}))
    assert sent == [], "time alone is no news"

    ready = loading.model_copy(update={"cycling": None, "used_up": True})
    await show.update(fight(ann.model_copy(update={"cards": {"0": ready}})))
    [update] = sent
    assert update.changes == {
        "until": None,
        "fighters": {
            "fighter:ann": {"cards": {"0": {"cycling": None, "used_up": True}}},
            "fighter:bob": None,
        },
    }


def attack(**more: Any) -> Attack:
    values: dict[str, Any] = {"t": 1, "fighter": "1", "target": "2", "slot": 0, "weapon": "a/gun"}
    values |= {
        "hit_chance": 90,
        "hit": True,
        "crit": True,
        "damage": 5,
        "target_health": 4,
        "ammo": 1,
    }
    return Attack.model_validate(values | more)


@pytest.mark.parametrize(
    ("event", "shown"),
    [
        (
            attack(),
            {"type": "attack", "by": "fighter:1", "outcome": "crit", "amount": 5, "health": 4},
        ),
        (attack(hit=False, crit=False, damage=0), {"outcome": "miss", "amount": 0}),
        (attack(blocked=True, damage=0), {"outcome": "blocked"}),
        (
            DamageDealt(t=1, fighter="2", source="1", card="a/x", damage=3.14, health=2),
            {"type": "damage", "amount": 3.1},
        ),
        (
            Healed(t=1, fighter="2", source="1", card="a/x", amount=3, health=7),
            {"type": "heal", "amount": 3},
        ),
        (HealthSet(t=1, fighter="2", card="a/x", health=1), {"type": "saved", "health": 1}),
        (HealthCapped(t=1, fighter="2", health=8), {"type": "capped", "health": 8}),
        (Died(t=1, fighter="2"), {"type": "died"}),
    ],
)
def test_events_say_who_it_happened_to_and_when(event: TimelineEvent, shown: dict[str, Any]):
    described: FightEvent | None = describe_event(event, 11, {}, {})
    assert described is not None
    data = described.model_dump()
    assert data | shown == data
    assert (data["fighter"], data["t"]) == ("fighter:2", 11)


def test_sprites_use_their_own_pictures_or_the_standard_ones(demo_game: CardsGame):
    cards = demo_game.card_by_id
    hero = next(card for card in demo_game.cards if card.kind == "character")
    gun = next(card for card in demo_game.cards if isinstance(card, WeaponCard))
    spell = next(card for card in demo_game.cards if isinstance(card, AbilityCard))
    assert isinstance(hero, Character)
    sprites = demo_game.sprites

    plain = sprite_of(Combatant(name="Ann", character=hero, action_cards=(spell, gun)), demo_game)
    assert plain == SpriteView(hand=sprites.hand, held=demo_game.image_of(spell))
    assert sprite_of(Combatant(name="Ann", character=hero), demo_game).held is None
    dressed = hero.model_copy(update={"sprite": Sprite(head="head.png", hand="h.png", hat="t.png")})
    own = sprite_of(Combatant(name="Ann", character=dressed), demo_game)
    assert own == SpriteView(head="head.png", hand="h.png", hat="t.png")

    blade = gun.model_copy(update={"weapon_type": "melee"})
    odd = gun.model_copy(update={"weapon_type": "laser"})
    assert held_image(blade, demo_game) == sprites.weapon_types["melee"]
    assert held_image(odd, demo_game) == sprites.weapon
    assert held_image(blade.model_copy(update={"held_image": "x.png"}), demo_game) == "x.png"

    held = held_images(demo_game.cards, demo_game)
    assert gun.id in held
    assert hero.id not in held
    event = describe_event(attack(weapon=gun.id), 11, cards, held)
    assert isinstance(event, AttackHappened)
    assert (event.held, event.weapon_type) == (held[gun.id], gun.weapon_type)


def test_the_standard_pictures_exist():
    sprites = SpriteSettings()
    assets = Path(tg_feature_cards.__file__).parent / "assets"
    for path in (sprites.hand, sprites.weapon, *sprites.weapon_types.values()):
        assert (assets / path).is_file()


def test_what_a_view_has_no_use_for_is_left_out():
    assert describe_event(Idled(t=1, fighter="2"), 11, {}, {}) is None
