"""A fight as the overlay gets it: the state, which is enough to draw it at any moment, and the
events, which say what led to it.

All times are seconds on the clock that is sent along. What is ``None`` is left out.
"""

from collections.abc import Mapping, Sequence
from typing import Annotated, Literal

from pydantic import Field, JsonValue

from tg_feature_cards.domain import Card, StrictModel, WeaponCard
from tg_feature_cards.domain.combat import (
    ActionUsed,
    Attack,
    Combatant,
    DamageDealt,
    Died,
    FighterJoined,
    Healed,
    HealthCapped,
    HealthSet,
    TimelineEvent,
)

type ViewName = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]+$")]
"""The name of a script in ``overlays/views/``, without ``.js``."""
type Phase = Literal["sign_up", "start", "fight", "over"]
"""``start``: everybody is there, and the fight is about to begin."""
type Pace = Literal["usual", "faster", "slower"]
type Role = Literal["fighter", "ally", "boss"]


class Progress(StrictModel):
    """Something that gets ready, from ``since`` until ``until``."""

    since: float
    until: float
    pace: Pace = "usual"
    """Whether it takes unusually long or short."""
    busy: bool = False
    """It gets ready again and again, too fast to follow."""


class CardView(StrictModel):
    """A card somebody fights with."""

    name: str
    kind: str
    place: Literal["character", "action", "passive"]
    """What it is for them: who they are, a card they act with, or one that works by itself."""
    weapon_type: str | None = None
    image: str
    color: str
    cycling: Progress | None = None
    reloading: Progress | None = None
    used_up: bool = False
    """It has no uses left in this fight."""
    burned: bool = False
    """It is a consumable that is gone for good."""


class SpriteView(StrictModel):
    """The pictures of a fighter for views that move them, all below the assets folder."""

    head: str | None = None
    """Head and body in one. ``None``: the fighter's image, in a circle."""
    hand: str
    hat: str | None = None
    held: str | None = None
    """What they have in their hands when the fight begins."""


class FighterView(StrictModel):
    name: str
    image: str
    """Below the assets folder."""
    sprite: SpriteView | None = None
    side: int
    """Who has the same number fights together."""
    role: Role = "fighter"
    label: str | None = None
    """Shown before the name."""
    health: float | None = None
    """Like the next two, only once the fight has started."""
    max_health: float | None = None
    alive: bool | None = None
    acts: Progress | None = None
    """Until the next action, for views that show how fast somebody is."""
    cards: dict[str, CardView] | None = None
    """By a key of their own, for views that show them."""


class FightView(StrictModel):
    """Everything about a fight now."""

    view: str
    """The script that draws it."""
    phase: Phase
    outcome: str | None = None
    """Once it is ``over``."""
    winner: int | None = None
    """The side that has won, for fights between equals."""
    headline: str | None = None
    count: str | None = None
    """How many take part, as a text."""
    time: float
    """When it was like this."""
    since: float | None = None
    """When the phase began, for views that need it."""
    until: float | None = None
    """When the phase ends, if that is known."""
    paused: bool = False
    fighters: dict[str, FighterView]
    """By :func:`key_of` their id, in the order they joined."""
    detailed_fighters: int | None = None
    """For views that show only some of them in detail."""
    fade_ms: int = 0
    """How long the view takes to disappear."""
    look: dict[str, JsonValue] | None = None
    """The view's own settings."""


class _Happened(StrictModel):
    t: float
    fighter: str
    """Who it happened to: a key of :attr:`FightView.fighters`."""


class AttackHappened(_Happened):
    type: Literal["attack"] = "attack"
    by: str
    """The attacker's key."""
    outcome: Literal["miss", "blocked", "hit", "crit"]
    card: str | None = None
    """The weapon: a key of the attacker's :attr:`FighterView.cards`, if they are shown."""
    weapon_type: str | None = None
    held: str | None = None
    """Its picture, like :attr:`SpriteView.held`."""
    amount: float
    text: str | None = None
    """The amount as the settings want it written, like in :class:`HealthChanged`."""
    health: float
    """After it, like in the other events."""


class CardUsed(_Happened):
    """An action card that is no weapon. What it does follows as events of its own."""

    type: Literal["action"] = "action"
    name: str
    card: str | None = None
    held: str | None = None


class CardWorked(_Happened):
    """A card did something by itself. Only for fighters whose cards are shown."""

    type: Literal["rule"] = "rule"
    name: str
    """Of what worked: a weapon's passive has a name of its own."""
    card: str


class HealthChanged(_Happened):
    type: Literal["damage", "heal"]
    amount: float
    text: str | None = None
    health: float


class HealthBecame(_Happened):
    """``saved``: a card set it. ``capped``: the max health dropped below it."""

    type: Literal["saved", "capped"]
    health: float


class FighterChanged(_Happened):
    """``idle``: it was their turn, but none of their cards was ready."""

    type: Literal["joined", "died", "idle"]


type FightEvent = (
    AttackHappened | CardUsed | CardWorked | HealthChanged | HealthBecame | FighterChanged
)


def key_of(fighter_id: str) -> str:
    # JavaScript sorts keys that are numbers (viewers' ids) instead of keeping their order.
    return f"fighter:{fighter_id}"


def describe_fighters(
    sides: Sequence[Sequence[Combatant]],
    health: Mapping[str, tuple[float, float]],
    *,
    image_of: Mapping[str, str],
    sprites: Mapping[str, SpriteView] | None = None,
    roles: Mapping[str, tuple[Role, str | None]] | None = None,
) -> dict[str, FighterView]:
    """``health``: fighter id → now and at most, empty before the fight. ``image_of``: id of
    their character → image. ``sprites``: by fighter id.
    ``roles``: fighter id → role and label, for those who have one."""
    shown: dict[str, FighterView] = {}
    for side, fighters in enumerate(sides):
        for fighter in fighters:
            role, label = (roles or {}).get(fighter.id, ("fighter", None))
            now, most = health.get(fighter.id, (None, None))
            shown[key_of(fighter.id)] = FighterView(
                name=fighter.name,
                image=image_of[fighter.character.id],
                sprite=(sprites or {}).get(fighter.id),
                side=side,
                role=role,
                label=label,
                health=None if now is None else round(now, 1),
                max_health=None if most is None else round(most, 1),
                alive=None if now is None else now > 0,
            )
    return shown


def describe_event(
    event: TimelineEvent, at: float, cards: Mapping[str, Card], held: Mapping[str, str]
) -> FightEvent | None:
    """``at``: when it happened, on the clock of the overlay. ``held``: card id → what it looks
    like in somebody's hands. ``None``: nothing to show."""
    match event:
        case Attack():
            weapon = cards.get(event.weapon)
            return AttackHappened(
                t=at,
                fighter=key_of(event.target),
                by=key_of(event.fighter),
                outcome=event.outcome,
                weapon_type=weapon.weapon_type if isinstance(weapon, WeaponCard) else None,
                held=held.get(event.weapon),
                amount=round(event.damage, 1),
                health=round(event.target_health, 1),
            )
        case ActionUsed():
            return CardUsed(
                t=at,
                fighter=key_of(event.fighter),
                name=cards[event.card].name,
                held=held.get(event.card),
            )
        case DamageDealt():
            return HealthChanged(
                type="damage",
                t=at,
                fighter=key_of(event.fighter),
                amount=round(event.damage, 1),
                health=round(event.health, 1),
            )
        case Healed():
            return HealthChanged(
                type="heal",
                t=at,
                fighter=key_of(event.fighter),
                amount=round(event.amount, 1),
                health=round(event.health, 1),
            )
        case HealthSet() | HealthCapped():
            return HealthBecame(
                type="saved" if isinstance(event, HealthSet) else "capped",
                t=at,
                fighter=key_of(event.fighter),
                health=round(event.health, 1),
            )
        case Died():
            return FighterChanged(type="died", t=at, fighter=key_of(event.fighter))
        case FighterJoined():
            return FighterChanged(type="joined", t=at, fighter=key_of(event.fighter.id))
        case _:
            return None
