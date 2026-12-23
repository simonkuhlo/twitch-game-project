"""Duels on stream: challenges in chat, the fight, its replay in the overlay and stats.

1. ``!duel @bob`` challenges Bob; ``!duel`` alone is an open challenge anyone can accept.
2. ``!accept`` (or ``!decline``) answers it. On accept the fight is simulated right away,
   its result stored and burn traits used up (one transaction).
3. The replay goes into a queue: replays play one after another in the overlay, and the
   result is posted in chat when its replay ends, so chat doesn't spoil the fight.
4. ``!duelstats`` and ``!leaderboard`` read the stored results.
"""

import asyncio
import logging
import random
import sqlite3
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from typing import Protocol, Self

from pydantic import BaseModel, Field, JsonValue, model_validator

from tg_contracts import ActionTriggered, SendChatMessage, Viewer
from tg_feature_cards import store
from tg_feature_cards.chat import fit_chat_message
from tg_feature_cards.domain import Catalog, Loadout, StrictModel
from tg_feature_cards.domain.combat import Combatant, CombatResult, CombatRules, combatant, simulate
from tg_feature_cards.domain.duels import Challenge, Challenges, Duelist
from tg_feature_cards.duels.replay import ReplaySettings
from tg_runtime import FeatureContext, FeatureStorage, log_fields

logger = logging.getLogger(__name__)


class DuelTexts(StrictModel):
    """Chat texts of duels. ``{placeholders}`` are filled in."""

    challenge: str = (
        "⚔️ {challenger} challenges {target} to a duel! {target}, type !accept or !decline "
        "within {timeout} seconds."
    )
    open_challenge: str = (
        "⚔️ {challenger} is looking for a duel! Type !accept within {timeout} seconds to fight."
    )
    unknown_player: str = "{viewer}, {target} hasn't played yet."
    self_challenge: str = "{viewer}, you can't duel yourself."
    no_weapon: str = "{viewer}: {player} needs a weapon equipped to duel."
    cooldown: str = "{viewer}, you can challenge again in {seconds} seconds."
    nothing_to_accept: str = "{viewer}, there is no challenge for you right now."
    declined: str = "{target} declined {challenger}'s challenge."
    busy: str = "{viewer}, the arena is full. Accept again in a moment."
    starting: str = "⚔️ {a} vs {b}: the duel begins!"
    """Posted when the replay starts in the overlay."""
    won: str = "🏆 {winner} defeats {loser}!{burned}"
    draw: str = "{a} and {b} fight to a draw.{burned}"
    burned: str = " {player} used up {cards}."
    """Appended to ``won`` / ``draw`` once per player who used up burn traits."""
    stats: str = "{player}: {wins} wins, {losses} losses, {draws} draws."
    leaderboard: str = "🏆 Top duelists: {entries}"
    leaderboard_entry: str = "{rank}. {player} ({wins}W/{losses}L)"
    leaderboard_empty: str = "No duels yet. Challenge someone with !duel!"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        try:
            self.challenge.format(challenger="c", target="t", timeout=1)
            self.open_challenge.format(challenger="c", timeout=1)
            self.unknown_player.format(viewer="v", target="t")
            self.self_challenge.format(viewer="v")
            self.no_weapon.format(viewer="v", player="p")
            self.cooldown.format(viewer="v", seconds=1)
            self.nothing_to_accept.format(viewer="v")
            self.declined.format(challenger="c", target="t")
            self.busy.format(viewer="v")
            self.starting.format(a="a", b="b")
            self.won.format(winner="w", loser="l", burned="")
            self.draw.format(a="a", b="b", burned="")
            self.burned.format(player="p", cards="c")
            self.stats.format(player="p", wins=1, losses=1, draws=1)
            self.leaderboard.format(entries="e")
            self.leaderboard_entry.format(rank=1, player="p", wins=1, losses=1, draws=1)
            self.leaderboard_empty.format()
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
        return self


class DuelSettings(StrictModel):
    challenge_timeout: int = Field(default=60, ge=5)
    """Seconds a challenge waits for an answer."""
    cooldown: int = Field(default=60, ge=0)
    """Seconds a viewer waits between two challenges."""
    max_waiting: int = Field(default=3, ge=0)
    """Replays that may wait while one plays. Accepting more is refused ("arena full")."""
    leaderboard_size: int = Field(default=5, ge=1, le=20)
    """Players listed by ``!leaderboard``."""
    page_history: int = Field(default=10, ge=0, le=100)
    """Latest duels a viewer sees on their cards page. 0: only the stats."""
    admin_history: int = Field(default=50, ge=1, le=1000)
    """Latest duels of a player the admin panel lists."""
    replay: ReplaySettings = ReplaySettings()
    texts: DuelTexts = DuelTexts()


@dataclass(frozen=True, kw_only=True)
class Replay:
    """A fought duel waiting for its turn in the overlay.

    ``starting`` / ``result`` are chat messages around the replay; leave them out for a
    silent preview (admin simulator) that only plays the overlay cue.
    """

    cue: dict[str, JsonValue]
    duration_ms: int
    starting: str | None = None
    result: str | None = None


class ArenaFull(Exception):
    """The duel replay queue can't take more replays now."""


class ReplayCue(Protocol):
    """Makes a fight's ``duel`` cue: its data and duration in milliseconds."""

    def __call__(
        self, result: CombatResult, fighters: Sequence[Combatant]
    ) -> tuple[dict[str, JsonValue], int]: ...


class DuelPreview(Protocol):
    async def __call__(self, *, cue: dict[str, JsonValue], duration_ms: int) -> None: ...


def target_login(user_input: str | None) -> str | None:
    """``"@Bob some words"`` → ``"bob"``; nothing → ``None`` (an open challenge)."""
    words = (user_input or "").split()
    if not words:
        return None
    return words[0].removeprefix("@").lower() or None


def setup_duels[S: BaseModel](
    ctx: FeatureContext[S],
    catalog: Catalog,
    combat: CombatRules,
    duels: DuelSettings,
    cue_of: ReplayCue,
    storage: FeatureStorage,
    *,
    auto_equip: bool = True,
    clock: Callable[[], float] = time.monotonic,
    rng: random.Random | None = None,
) -> DuelPreview:
    """Register the duel actions. ``cue_of`` makes the replay of a fight; ``clock`` and
    ``rng`` can be replaced in tests.

    Returns a callable that enqueues a silent duel replay (overlay only, no chat, no DB).
    It raises :class:`ArenaFull` when the arena is as full as real duels allow.
    """
    texts = duels.texts
    challenges = Challenges(timeout=duels.challenge_timeout, cooldown=duels.cooldown)
    queue: asyncio.Queue[Replay] = asyncio.Queue()
    playing = False
    worker: asyncio.Task[None] | None = None
    rng = rng or random.Random()

    async def say(text: str, event: ActionTriggered | None = None) -> None:
        reply_to = event.chat_message_id if event else None
        await ctx.publish(
            SendChatMessage(text=fit_chat_message(text), reply_to_message_id=reply_to)
        )

    def waiting() -> int:
        return queue.qsize() + (1 if playing else 0)

    async def play_replays() -> None:
        nonlocal playing
        while True:
            replay = await queue.get()
            playing = True
            try:
                if replay.starting is not None:
                    await say(replay.starting)
                await ctx.play_cue("duel", duration_ms=replay.duration_ms, **replay.cue)
                await asyncio.sleep(replay.duration_ms / 1000)
                if replay.result is not None:
                    await say(replay.result)
            finally:
                playing = False

    def enqueue(replay: Replay) -> None:
        nonlocal worker
        queue.put_nowait(replay)
        if worker is None or worker.done():
            worker = ctx.spawn(play_replays(), name="duel_replays")

    async def enqueue_preview(*, cue: dict[str, JsonValue], duration_ms: int) -> None:
        if waiting() > duels.max_waiting:
            raise ArenaFull("The arena is full. Try again when the current replay is done.")
        enqueue(Replay(cue=cue, duration_ms=duration_ms))

    def fighter_of(db_view: tuple[dict[str, int], str, Loadout], name: str) -> Combatant:
        _, character_id, loadout = db_view
        return combatant(name, catalog.character(character_id), loadout, catalog.card_by_id)

    async def duel(event: ActionTriggered) -> None:
        viewer = event.viewer
        me = Duelist(id=viewer.id, name=viewer.display_name)
        wait = challenges.cooldown_left(viewer.id, clock())
        if wait > 0:
            await say(texts.cooldown.format(viewer=me.name, seconds=int(wait) + 1), event)
            return
        login = target_login(event.user_input)
        target: Duelist | None = None
        if login is not None:
            if login == viewer.login:
                await say(texts.self_challenge.format(viewer=me.name), event)
                return
            found = await storage.run(partial(store.player_by_login, login=login))
            if found is None:
                await say(texts.unknown_player.format(viewer=me.name, target=login), event)
                return
            target = Duelist(id=found[0], name=found[1])
        mine = await storage.run(
            lambda db: (
                store.ensure_player(db, catalog, viewer, equip=auto_equip),
                store.player_view(db, catalog, viewer.id),
            )[1]
        )
        if not fighter_of(mine, me.name).weapons:
            await say(texts.no_weapon.format(viewer=me.name, player=me.name), event)
            return
        challenges.challenge(me, target, clock())
        if target is None:
            text = texts.open_challenge.format(challenger=me.name, timeout=duels.challenge_timeout)
        else:
            text = texts.challenge.format(
                challenger=me.name, target=target.name, timeout=duels.challenge_timeout
            )
        logger.info(
            "%s challenges %s",
            me.name,
            target.name if target else "anyone",
            extra=log_fields(target=target.id if target else None),
        )
        await say(text, event)

    async def accept(event: ActionTriggered) -> None:
        # Loading the cards takes a moment in which others can answer the same challenge.
        # Whoever removes it gets the duel; the others try the next challenge.
        while (challenge := challenges.acceptable_by(event.viewer.id, clock())) is not None:
            if waiting() > duels.max_waiting:
                await say(texts.busy.format(viewer=event.viewer.display_name), event)
                return
            fighters = await load_fighters(challenge, event.viewer)
            for fighter in fighters:
                if not fighter.weapons:  # the challenge stays open for others
                    await say(
                        texts.no_weapon.format(
                            viewer=event.viewer.display_name, player=fighter.name
                        ),
                        event,
                    )
                    return
            if challenges.remove(challenge):
                await fight(challenge, event.viewer, fighters)
                return
        await say(texts.nothing_to_accept.format(viewer=event.viewer.display_name), event)

    async def load_fighters(challenge: Challenge, viewer: Viewer) -> tuple[Combatant, Combatant]:
        a_name = challenge.challenger.name
        b_name = viewer.display_name if viewer.display_name != a_name else f"{a_name} (2)"

        def both_views(
            db: sqlite3.Connection,
        ) -> tuple[tuple[dict[str, int], str, Loadout], tuple[dict[str, int], str, Loadout]]:
            store.ensure_player(db, catalog, viewer, equip=auto_equip)
            a = store.player_view(db, catalog, challenge.challenger.id)
            b = store.player_view(db, catalog, viewer.id)
            return a, b

        a_view, b_view = await storage.run(both_views)
        return fighter_of(a_view, a_name), fighter_of(b_view, b_name)

    async def fight(
        challenge: Challenge, viewer: Viewer, fighters: tuple[Combatant, Combatant]
    ) -> None:
        a, b = fighters
        seed = rng.randrange(2**31)
        result = simulate([[a], [b]], combat, random.Random(seed))
        ids = (challenge.challenger.id, viewer.id)
        await storage.run(
            partial(
                store.record_duel,
                duel=store.DuelRecord(
                    fought_at=datetime.now(UTC).isoformat(timespec="seconds"),
                    seed=seed,
                    player_a=ids[0],
                    player_b=ids[1],
                    character_a=a.character.id,
                    character_b=b.character.id,
                    winner=None if result.winner is None else ids[result.winner],
                    duration=result.duration,
                    burned_a=result.burned[a.name],
                    burned_b=result.burned[b.name],
                ),
            )
        )
        logger.info(
            "Duel %s vs %s: %s",
            a.name,
            b.name,
            "draw" if result.winner is None else f"{(a, b)[result.winner].name} wins",
            extra=log_fields(seed=seed, duration=result.duration),
        )
        cue, duration_ms = cue_of(result, (a, b))
        enqueue(
            Replay(
                cue=cue,
                duration_ms=duration_ms,
                starting=texts.starting.format(a=a.name, b=b.name),
                result=result_text(result, (a, b)),
            )
        )

    def result_text(result: CombatResult, fighters: tuple[Combatant, Combatant]) -> str:
        burned = ""
        for fighter in fighters:
            if used := result.burned[fighter.name]:
                names = ", ".join(catalog.card_by_id[card_id].name for card_id in used)
                burned += texts.burned.format(player=fighter.name, cards=names)
        if result.winner is None:
            return texts.draw.format(a=fighters[0].name, b=fighters[1].name, burned=burned)
        winner, loser = fighters[result.winner], fighters[1 - result.winner]
        return texts.won.format(winner=winner.name, loser=loser.name, burned=burned)

    async def decline(event: ActionTriggered) -> None:
        challenge = challenges.decline(event.viewer.id, clock())
        if challenge is None:
            await say(texts.nothing_to_accept.format(viewer=event.viewer.display_name), event)
            return
        await say(
            texts.declined.format(
                challenger=challenge.challenger.name, target=event.viewer.display_name
            ),
            event,
        )

    async def duel_stats(event: ActionTriggered) -> None:
        login = target_login(event.user_input)
        player_id = event.viewer.id
        if login is not None and login != event.viewer.login:
            found = await storage.run(partial(store.player_by_login, login=login))
            if found is None:
                await say(
                    texts.unknown_player.format(viewer=event.viewer.display_name, target=login),
                    event,
                )
                return
            player_id = found[0]
        stats = await storage.run(partial(store.duel_stats, player_id=player_id))
        stats = stats or store.DuelStats(name=event.viewer.display_name)
        await say(
            texts.stats.format(
                player=stats.name, wins=stats.wins, losses=stats.losses, draws=stats.draws
            ),
            event,
        )

    async def leaderboard(event: ActionTriggered) -> None:
        board = await storage.run(partial(store.leaderboard, size=duels.leaderboard_size))
        if not board:
            await say(texts.leaderboard_empty.format(), event)
            return
        entries = ", ".join(
            texts.leaderboard_entry.format(
                rank=rank, player=s.name, wins=s.wins, losses=s.losses, draws=s.draws
            )
            for rank, s in enumerate(board, start=1)
        )
        await say(texts.leaderboard.format(entries=entries), event)

    ctx.action("duel", duel)
    ctx.action("accept_duel", accept)
    ctx.action("decline_duel", decline)
    ctx.action("duel_stats", duel_stats)
    ctx.action("duel_leaderboard", leaderboard)
    return enqueue_preview
