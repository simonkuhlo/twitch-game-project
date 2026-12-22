"""Turns a fight's timeline into the data of the ``duel`` cue.

Overlay templates can't run scripts, so the replay is pure CSS: every change (a health
bar state, a popup like "MISS" or "CRIT -60") is an element with its own ``at_ms``, which
the template uses as an ``animation-delay``. This module computes those times from combat
time and the replay speed in ``[settings.duels.replay]``.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Literal, Self

from pydantic import Field, JsonValue, model_validator

from tg_feature_cards.domain import Card, Character, StrictModel, effect_name
from tg_feature_cards.domain.combat import (
    Attack,
    Combatant,
    CombatResult,
    Died,
    HealthSet,
    ModifierAdded,
    Reloading,
    TraitFired,
)

type PopupKind = Literal["miss", "hit", "crit", "trait", "burn", "debuff", "reload", "ko", "saved"]


class ReplayTexts(StrictModel):
    """Texts shown in the replay. ``{placeholders}`` are filled in."""

    miss: str = "MISS"
    hit: str = "-{damage}"
    crit: str = "CRIT -{damage}"
    blocked: str = "BLOCKED"
    """A trait stopped a hit (e.g. a helmet)."""
    reloading: str = "Reloading"
    knocked_out: str = "K.O."
    saved: str = "{health} HP!"
    """A trait set the fighter's health (e.g. Resilience)."""
    win: str = "{winner} wins!"
    draw: str = "Draw!"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        try:
            self.hit.format(damage=1)
            self.crit.format(damage=1)
            self.saved.format(health=1)
            self.win.format(winner="w")
            for text in (self.miss, self.blocked, self.reloading, self.knocked_out, self.draw):
                text.format()
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
        return self


class ReplaySettings(StrictModel):
    """How the overlay replays a duel."""

    speed: float = Field(default=1, gt=0)
    """Combat seconds per real second: 1 = real time, 2 = twice as fast."""
    max_seconds: float | None = Field(default=None, gt=0)
    """If set, longer fights are sped up so the fight part takes at most this long."""
    intro_ms: int = Field(default=1500, ge=0)
    """Shown before the fight starts (names and loadouts)."""
    outro_ms: int = Field(default=4000, ge=0)
    """Shown after the fight (the winner)."""
    texts: ReplayTexts = ReplayTexts()

    def ms_per_second(self, combat_seconds: float) -> float:
        """Real milliseconds per second of combat for a fight of this length."""
        scale = 1000 / self.speed
        if self.max_seconds is not None and combat_seconds * scale > self.max_seconds * 1000:
            scale = self.max_seconds * 1000 / combat_seconds
        return scale


def replay_data(
    result: CombatResult,
    fighters: Sequence[Combatant],
    *,
    replay: ReplaySettings,
    cards: Mapping[str, Card],
    character_image: Mapping[str, str],
) -> tuple[dict[str, JsonValue], int]:
    """The ``duel`` cue's data and its duration in milliseconds.

    ``fighters`` in side order (the first is side 0); ``character_image`` maps a character
    id to its image path below the assets folder.
    """
    texts = replay.texts
    scale = replay.ms_per_second(result.duration)

    def at(t: float) -> int:
        return replay.intro_ms + round(t * scale)

    def effect_of(card_id: str) -> str:
        card = cards.get(card_id)
        return effect_name(card) if card else card_id

    max_health = {f.name: f.character.stats.max_health for f in fighters}
    started = result.timeline[0]
    if started.type == "combat_started":
        max_health |= {info.name: info.max_health for info in started.fighters}
    health: dict[str, list[JsonValue]] = {f.name: [] for f in fighters}
    popups: dict[str, list[tuple[int, str, PopupKind]]] = {f.name: [] for f in fighters}

    def set_health(name: str, t: float, value: float) -> None:
        pct = 100 * value / max_health[name] if max_health[name] else 0
        health[name].append({"at_ms": at(t), "pct": round(pct, 1), "value": round(value)})

    for event in result.timeline:
        match event:
            case Attack(hit=False):
                popups[event.target].append((at(event.t), texts.miss, "miss"))
            case Attack(blocked=True):
                popups[event.target].append((at(event.t), texts.blocked, "saved"))
            case Attack():
                damage = f"{event.damage:.0f}"
                text = (texts.crit if event.crit else texts.hit).format(damage=damage)
                popups[event.target].append((at(event.t), text, "crit" if event.crit else "hit"))
                set_health(event.target, event.t, event.target_health)
            case TraitFired():
                card = cards.get(event.card)
                kind: PopupKind = "burn" if card and card.kind == "burn_trait" else "trait"
                popups[event.fighter].append((at(event.t), effect_of(event.card), kind))
            case ModifierAdded() if event.fighter != event.source:
                popups[event.fighter].append((at(event.t), effect_of(event.card), "debuff"))
            case Reloading():
                popups[event.fighter].append((at(event.t), texts.reloading, "reload"))
            case HealthSet():
                text = texts.saved.format(health=f"{event.health:g}")
                popups[event.fighter].append((at(event.t), text, "saved"))
                set_health(event.fighter, event.t, event.health)
            case Died():
                popups[event.fighter].append((at(event.t), texts.knocked_out, "ko"))
            case _:
                pass

    shown: list[JsonValue] = []
    for side, fighter in enumerate(fighters):
        lanes: Counter[int] = Counter()
        fighter_popups: list[JsonValue] = []
        for at_ms, text, kind in popups[fighter.name]:
            # Popups at the same moment get their own lane, so they don't overlap.
            fighter_popups.append(
                {"at_ms": at_ms, "text": text, "kind": kind, "lane": lanes[at_ms]}
            )
            lanes[at_ms] += 1
        shown.append(
            {
                "name": fighter.name,
                "side": side,
                "character": fighter.character.name,
                "image": character_image.get(fighter.character.id, ""),
                "max_health": round(max_health[fighter.name]),
                "weapons": [card.name for card in fighter.weapons],
                "traits": [card.name for card in fighter.traits],
                "health": health[fighter.name],
                "popups": fighter_popups,
                "won": result.winner == side,
            }
        )

    combat_ms = round(result.duration * scale)
    end_ms = replay.intro_ms + combat_ms
    if result.winner is None:
        outcome = texts.draw
    else:
        outcome = texts.win.format(winner=fighters[result.winner].name)
    data: dict[str, JsonValue] = {
        "fighters": shown,
        "intro_ms": replay.intro_ms,
        "combat_ms": combat_ms,
        "end_ms": end_ms,
        "outro_ms": replay.outro_ms,
        "result": outcome,
    }
    return data, end_ms + replay.outro_ms


def character_images(characters: Sequence[Character], default: str) -> dict[str, str]:
    return {character.id: character.image or default for character in characters}
