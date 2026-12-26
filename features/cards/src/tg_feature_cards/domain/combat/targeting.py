"""Targeting: which enemy an attack goes to.

It is random, weighted by the enemies' ``threat``. A fighter can prefer some of them
(:class:`~tg_feature_cards.domain.traits.Targeting`): their threat is multiplied, so a
preference and cards that draw attacks work together.

A new preference is a name in ``Preference`` and a score in ``_SCORES``.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from tg_feature_cards.domain.traits import Preference, Targeting


@dataclass(frozen=True, kw_only=True)
class Candidate:
    """What counts about an enemy who could be attacked."""

    threat: float
    health: float
    """What is left of their max health, 1: all of it."""
    damage_dealt: float
    """To the attacker, so far."""
    last_target: bool
    """The attacker's last attack went to them."""


_SCORES: Mapping[Preference, Callable[[Candidate], float]] = {
    "none": lambda c: 0,
    "lowest_health": lambda c: -c.health,
    "highest_health": lambda c: c.health,
    "last_target": lambda c: c.last_target,
    "most_damage": lambda c: c.damage_dealt,
}
"""Those with the highest score are preferred, all of them if several share it."""


def target_weights(candidates: Sequence[Candidate], targeting: Targeting) -> list[float]:
    """How likely each of the candidates (at least one) is attacked, relative to the others."""
    threats = [c.threat for c in candidates]
    if not any(threats):  # nobody draws attacks, but somebody has to be attacked
        threats = [1.0] * len(candidates)
    scores = [_SCORES[targeting.prefer](c) for c in candidates]
    best = max(scores)
    return [
        threat * (targeting.strength if score == best else 1)
        for threat, score in zip(threats, scores, strict=True)
    ]
