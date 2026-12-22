"""Matchmaking rules for duels: who challenged whom, until when, and cooldowns.

Pure bookkeeping with an injected clock (``now``, in seconds), so it is tested without
waiting. It lives in memory: pending challenges are lost on a restart, which only means
they have to be repeated.

- A **named challenge** is addressed to one player; only they can accept or decline it.
- An **open challenge** (no target) can be accepted by anyone but the challenger.
- A challenge expires after ``timeout`` seconds without an answer.
- A challenger has to wait ``cooldown`` seconds between two challenges. A new challenge
  replaces their pending one.
- Accepting takes the oldest challenge addressed to the player, else the oldest open one.
"""

from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class Duelist:
    """A player as matchmaking knows them."""

    id: str
    """Twitch user id, the player id in the database."""
    name: str
    """Display name."""


@dataclass(frozen=True, kw_only=True)
class Challenge:
    challenger: Duelist
    target: Duelist | None
    """``None``: an open challenge."""
    expires_at: float


class Challenges:
    def __init__(self, *, timeout: float, cooldown: float) -> None:
        self.timeout = timeout
        self.cooldown = cooldown
        self._pending: list[Challenge] = []  # oldest first
        self._last_challenge: dict[str, float] = {}

    def cooldown_left(self, player_id: str, now: float) -> float:
        """Seconds until ``player_id`` may challenge again; 0 if they may now."""
        last = self._last_challenge.get(player_id)
        return 0.0 if last is None else max(0.0, last + self.cooldown - now)

    def challenge(self, challenger: Duelist, target: Duelist | None, now: float) -> Challenge:
        """Record a challenge (check :meth:`cooldown_left` first). Replaces a pending one."""
        if target is not None and target.id == challenger.id:
            raise ValueError("a player can't challenge themselves")
        self._prune(now)
        self._pending = [c for c in self._pending if c.challenger.id != challenger.id]
        challenge = Challenge(challenger=challenger, target=target, expires_at=now + self.timeout)
        self._pending.append(challenge)
        self._last_challenge[challenger.id] = now
        return challenge

    def acceptable_by(self, player_id: str, now: float) -> Challenge | None:
        """The challenge ``player_id`` would accept now, without taking it."""
        self._prune(now)
        named = [c for c in self._pending if c.target is not None and c.target.id == player_id]
        if named:
            return named[0]
        return next(
            (c for c in self._pending if c.target is None and c.challenger.id != player_id),
            None,
        )

    def decline(self, player_id: str, now: float) -> Challenge | None:
        """Remove the oldest challenge addressed to ``player_id`` and return it.

        Open challenges can't be declined, only left to expire.
        """
        self._prune(now)
        for challenge in self._pending:
            if challenge.target is not None and challenge.target.id == player_id:
                self.remove(challenge)
                return challenge
        return None

    def remove(self, challenge: Challenge) -> bool:
        """Take ``challenge`` out. ``False`` if it was already gone (answered or replaced)."""
        before = len(self._pending)
        self._pending = [c for c in self._pending if c is not challenge]
        return len(self._pending) < before

    def pending(self, now: float) -> list[Challenge]:
        self._prune(now)
        return list(self._pending)

    def _prune(self, now: float) -> None:
        self._pending = [c for c in self._pending if c.expires_at > now]
