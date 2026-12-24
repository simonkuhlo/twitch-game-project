"""Matchmaking rules for duels: who challenged whom, until when, and cooldowns.

Pure bookkeeping with an injected clock (``now``, in seconds), so it is tested without
waiting. It lives in memory: pending challenges are lost on a restart, which only means
they have to be repeated.

- A **named challenge** is addressed to one player; only they can accept or decline it.
- An **open challenge** (no target) can be accepted by anyone but the challenger: they wait
  for whoever comes.
- Two players who want to fight each other are **matched** without an answer: whoever wants a
  duel first looks for a fitting challenge that waits already (:meth:`Challenges.matching`).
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
    redemption_id: str | None = None
    """The channel point redemption that paid for it, if one did."""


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

    def challenge(
        self,
        challenger: Duelist,
        target: Duelist | None,
        now: float,
        *,
        redemption_id: str | None = None,
    ) -> Challenge:
        """Record a challenge (check :meth:`cooldown_left` first). Replaces a pending one."""
        if target is not None and target.id == challenger.id:
            raise ValueError("a player can't challenge themselves")
        self.withdraw(challenger.id, now)
        challenge = Challenge(
            challenger=challenger,
            target=target,
            expires_at=now + self.timeout,
            redemption_id=redemption_id,
        )
        self._pending.append(challenge)
        self._last_challenge[challenger.id] = now
        return challenge

    def matching(self, player_id: str, target_id: str | None, now: float) -> list[Challenge]:
        """The challenges ``player_id`` could answer now, best first, without taking one:
        those addressed to them, then open ones, each oldest first. With ``target_id`` only
        that player's."""
        self._prune(now)
        others = [
            c
            for c in self._pending
            if c.challenger.id != player_id and target_id in (None, c.challenger.id)
        ]
        named = [c for c in others if c.target is not None and c.target.id == player_id]
        return named + [c for c in others if c.target is None]

    def acceptable_by(self, player_id: str, now: float) -> Challenge | None:
        """The challenge ``player_id`` would accept now, without taking it."""
        return next(iter(self.matching(player_id, None, now)), None)

    def withdraw(self, player_id: str, now: float) -> Challenge | None:
        """Remove the challenge ``player_id`` made and return it."""
        self._prune(now)
        mine = next((c for c in self._pending if c.challenger.id == player_id), None)
        if mine is not None:
            self.remove(mine)
        return mine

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
