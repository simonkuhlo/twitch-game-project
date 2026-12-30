"""Boss fights: sign-up, the fight in real time, and its result.

0. An admin has set up who fights: the boss and, if they like, allies (:mod:`.setup`). They
   fight from the start and never decide anything: without viewers, there is no fight, and when
   all viewers are dead, it is lost.
1. ``open_boss_fight`` opens the sign-up. From then on until the end, ``join_boss_fight`` is
   available, and there are no duels.
2. After ``sign_up_seconds``, and once it has the stage of the combat overlay, the fight starts
   with everybody who signed up. Duel replays that were waiting already come first. Everybody's
   loadout is read now, so they could still change it during the sign-up.
3. A task keeps the combat engine in step with the real clock. Who joins meanwhile enters the
   running fight at once, with the loadout they have at that moment.
4. The fight is stored, and the consumables that fired are used up. A fight that is cancelled
   or fails is not stored and costs nothing.
5. The result is posted in chat and shown in the overlay. When that is over, duels and the next
   boss fight are possible.

The combat overlay shows all of it (:mod:`.show`), from when it has the stage. If the streamer
cancels the show there, the fight is cancelled. In the admin area, a fight can be opened, started
before the sign-up time is over, paused, and cancelled. Switching scenes can open and pause it
too (:mod:`.scenes`).

A redemption is held until the fight has ended, then fulfilled. It is refunded if the viewer
can't join, or if there is no complete fight: nobody can fight, it fails or is cancelled, or
Twitch stops.

Everything that changes a fight happens between two ``await``s, so nothing else sees it half
done. After every ``await``, somebody else may have joined or the fight may be over.
"""

import asyncio
import logging
import math
import random
import sqlite3
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial

from pydantic import ValidationError

from tg_contracts import ActionTriggered, ServiceStateChanged, Viewer
from tg_feature_cards import store
from tg_feature_cards.bosses.setup import (
    BossFighters,
    BossSetup,
    boss_fighters,
    setup_problems,
)
from tg_feature_cards.bosses.show import BossFightShow, Outcome
from tg_feature_cards.bosses.status import BossFighterStatus, BossFightStatus
from tg_feature_cards.combat_overlay.show import OVERLAY
from tg_feature_cards.domain.combat import (
    Combat,
    Combatant,
    CombatEnded,
    CombatResult,
)
from tg_feature_cards.duels.stream import Duels
from tg_feature_cards.fighters import read_fighter, read_viewer
from tg_feature_cards.replies import Replies
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureContext, FeatureStorage, Stopwatch, log_fields

logger = logging.getLogger(__name__)

OPEN = "open_boss_fight"
JOIN = "join_boss_fight"

VIEWERS = 0
BOSS = 1
"""The sides of a boss fight."""


class BossFightRefused(Exception):
    """What an admin wants isn't possible now. The text says why."""


class BossSetupRefused(Exception):
    """There can't be a fight with this setup."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__(" ".join(problems))
        self.problems = problems


class _Cancelled(Exception):
    """The fight is to end without a result."""


@dataclass(frozen=True, kw_only=True)
class _Entry:
    viewer: Viewer
    fighter: Combatant
    """During the sign-up as they were when they joined, only to be shown."""
    redemption_id: str | None


@dataclass(frozen=True, kw_only=True)
class _Running:
    combat: Combat
    seed: int
    started: float
    """When combat time 0 was, on the fight's watch."""


@dataclass(eq=False, kw_only=True)
class _BossFight:
    boss: Combatant
    allies: tuple[Combatant, ...]
    watch: Stopwatch
    """Runs from the opening of the sign-up, except while the fight is paused."""
    show: BossFightShow
    entries: dict[str, _Entry] = field(default_factory=dict[str, _Entry])
    """Viewer id → who takes part."""
    running: _Running | None = None
    """``None`` during the sign-up."""
    waiting: bool = False
    """The sign-up time is over, but something else has the stage."""
    start_now: bool = False
    """An admin has ended the sign-up."""
    auto_paused: bool = False
    """Paused by :meth:`BossFights.auto_pause`, and nobody has paused or continued it since."""
    cancelled: bool = False
    """It was cancelled, by an admin or on its stage. The task that runs the fight ends it at its
    next step."""
    ended: asyncio.Event = field(default_factory=asyncio.Event)
    """There is nothing more to show than how it ended."""
    over: bool = False
    """Nobody can join any more."""

    @property
    def team(self) -> list[Combatant]:
        """The viewers."""
        return [entry.fighter for entry in self.entries.values()]

    def check(self) -> None:
        if self.cancelled:
            raise _Cancelled

    def catch_up(self) -> None:
        """Run everything that has happened until now."""
        if self.running is not None:
            self.running.combat.advance(self.watch.time - self.running.started)


class BossFights:
    """At most one boss fight at a time."""

    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        storage: FeatureStorage,
        game: CardsGame,
        duels: Duels,
        *,
        rng: random.Random,
        now: Callable[[], float],
        sleep: Callable[[float], Awaitable[None]],
    ) -> None:
        self._ctx = ctx
        self._replies = Replies(ctx)
        self._storage = storage
        self._game = game
        self._duels = duels
        self._settings = game.boss_fight
        self._texts = game.boss_fight.texts
        self._setup: BossSetup | None = None
        """For the next fight, as saved. The running one keeps the fighters it began with."""
        self._next: BossFighters | None = None
        """The fighters of the setup; ``None``: there is none, or it doesn't work any more."""
        self._rules = game.combat.model_copy(
            update={"time_limit": game.boss_fight.time_limit, "time_limit_winner": BOSS}
        )
        self._rng = rng
        self._now = now
        self._sleep = sleep
        self._fight: _BossFight | None = None
        self._held: set[str] = set()
        """Redemptions that are neither fulfilled nor refunded yet."""
        self.on_end: Callable[[bool], None] | None = None
        """Called when a fight is over and the next one is possible, with ``False`` if it was
        cancelled. Not after an error."""

    def switch_actions(self) -> None:
        """Offer viewers what they can do now."""
        fight = self._fight
        self._ctx.switch_action(OPEN, on=self._next is not None and fight is None)
        self._ctx.switch_action(
            JOIN, on=fight is not None and not fight.over and not self._is_full(fight)
        )

    # --- Who fights ---

    async def load_setup(self) -> None:
        """Read the saved setup. Until then, it is as if there were none."""
        saved = await self._storage.run(store.boss_setup)
        if saved is None:
            return
        try:
            setup = BossSetup.model_validate_json(saved)
        except ValidationError as error:  # written by another version
            logger.warning("The saved boss fight can't be read, set it up again: %s", error)
            return
        if problems := setup_problems(self._game, setup):
            logger.warning(
                "There can't be a boss fight until it is set up again on the %s page: %s",
                self._game.boss_fight_title,
                " ".join(problems),
            )
        self._use(setup)

    async def save_setup(self, setup: BossSetup) -> None:
        """Set up the next fight. Raises :class:`BossSetupRefused`."""
        if problems := setup_problems(self._game, setup):
            raise BossSetupRefused(problems)
        await self._storage.run(partial(store.save_boss_setup, setup=setup.model_dump_json()))
        self._use(setup)

    def setup(self) -> tuple[BossSetup | None, list[str]]:
        """The saved setup, and why there can't be a fight with it."""
        problems = [] if self._setup is None else setup_problems(self._game, self._setup)
        return self._setup, problems

    def _use(self, setup: BossSetup) -> None:
        self._setup = setup
        works = not setup_problems(self._game, setup)
        self._next = boss_fighters(self._game, setup) if works else None
        self.switch_actions()

    # --- Opening ---

    async def open(self, event: ActionTriggered) -> None:
        """Open the sign-up."""
        try:
            await self.open_now()
        except BossFightRefused:  # the action is just being hidden
            await self._replies.refund(event.redemption_id)
        else:
            await self._replies.fulfill(event.redemption_id)

    async def open_now(self) -> None:
        """Open the sign-up. Like the other methods for admins, this may raise
        :class:`BossFightRefused`."""
        if self._fight is not None:
            raise BossFightRefused("There is a boss fight already.")
        if self._next is None:
            _, problems = self.setup()
            raise BossFightRefused(" ".join(["No boss fight is set up.", *problems]))
        boss, allies = self._next.boss, self._next.allies
        watch = Stopwatch(self._now)
        show = BossFightShow(self._ctx, self._game, boss, allies, watch)
        fight = self._fight = _BossFight(boss=boss, allies=allies, watch=watch, show=show)
        self.switch_actions()
        await self._duels.pause()
        logger.info("Sign-up for the fight against %s is open", fight.boss.name)
        self._ctx.spawn(self._run_to_end(fight), name="boss_fight")

    async def join(self, event: ActionTriggered) -> None:
        """Sign up, or enter the running fight. A refused redemption is refunded."""
        redemption_id = event.redemption_id
        if redemption_id is not None:
            self._held.add(redemption_id)  # before anything waits: Twitch may stop meanwhile
        try:
            refusal = await self._enter(event)
        except Exception:
            if redemption_id is not None:
                self._held.discard(redemption_id)  # the game host refunds it
            raise
        if refusal is not None:
            await self._refund(redemption_id)
            await self._replies.say(refusal.format(viewer=event.viewer.display_name), event)

    async def on_service_state(self, event: ServiceStateChanged) -> None:
        """Refund everybody when the system stops: the gateway stops before the game does, and
        only once this returns. If only the gateway is restarted, the fight goes on."""
        if event.service == "twitch" and event.state == "stopping":
            for redemption_id in list(self._held):
                await self._refund(redemption_id)

    # --- Admins ---

    def status(self) -> BossFightStatus:
        fight = self._fight
        shown = fight or self._next
        status = BossFightStatus(
            boss=shown and shown.boss.name, phase="none", places=self._settings.max_fighters
        )
        if fight is None:
            return status
        running, health = fight.running, dict[str, tuple[float, float]]()
        until = None
        if running is not None:
            health = running.combat.health()
            until = running.started + self._rules.time_limit
            status.boss_health, status.boss_max_health = health[fight.boss.id]
        elif not fight.waiting:
            until = self._settings.sign_up_seconds
        if fight.over:
            status.phase, until = "over", None
        elif running is not None:
            status.phase = "fight"
        else:
            status.phase = "waiting" if fight.waiting else "sign_up"
        status.paused = not fight.watch.running and not fight.over
        status.auto_paused = self.auto_paused
        if until is not None:
            status.seconds_left = max(until - fight.watch.time, 0)

        def shown_fighter(fighter: Combatant) -> BossFighterStatus:
            now, most = health.get(fighter.id, (None, None))
            return BossFighterStatus(
                id=fighter.id,
                name=fighter.name,
                character=fighter.character.name,
                health=now,
                max_health=most,
            )

        status.fighters = [shown_fighter(fighter) for fighter in fight.team]
        status.allies = [shown_fighter(ally) for ally in fight.allies]
        return status

    def start(self) -> None:
        """End the sign-up now. If something else has the stage, the fight waits for that."""
        fight = self._current()
        if fight.running is not None or fight.waiting:
            raise BossFightRefused("The sign-up is over already.")
        if not fight.entries:
            raise BossFightRefused("Nobody has joined yet.")
        fight.start_now = True
        fight.auto_paused = False
        fight.watch.resume()

    async def pause(self) -> None:
        """Stop the time, of the sign-up or the fight. Viewers can still join."""
        await self._pause(self._current(), auto=False)

    async def auto_pause(self) -> bool:
        """Pause it if it goes on. ``False``: there is nothing to pause."""
        fight = self._fight
        if fight is None or fight.over or not fight.watch.running:
            return False
        await self._pause(fight, auto=True)
        return True

    @property
    def auto_paused(self) -> bool:
        """Whether it is paused by :meth:`auto_pause`, and not by an admin."""
        return self._fight is not None and self._fight.auto_paused and not self._fight.over

    async def _pause(self, fight: _BossFight, *, auto: bool) -> None:
        fight.auto_paused = auto
        fight.watch.pause()
        fight.catch_up()
        await self._show(fight)

    async def resume(self) -> None:
        fight = self._current()
        fight.auto_paused = False
        fight.watch.resume()
        await self._show(fight)

    def cancel(self) -> None:
        """End the fight without a result. Everybody is refunded and keeps their cards."""
        fight = self._current()
        fight.cancelled = True
        self._close(fight)

    def _current(self) -> _BossFight:
        """The fight, as long as it can be changed."""
        if self._fight is None:
            raise BossFightRefused("There is no boss fight.")
        if self._fight.over:
            raise BossFightRefused("The boss fight is over already.")
        return self._fight

    # --- Joining ---

    async def _enter(self, event: ActionTriggered) -> str | None:
        """The text that says why not, or ``None``: they take part."""
        viewer, fight = event.viewer, self._fight
        if fight is None:
            return self._texts.no_fight
        if (refusal := self._refusal(fight, viewer)) is not None:
            return refusal
        fighter = await self._storage.run(
            partial(read_viewer, catalog=self._game, viewer=viewer, equip=self._game.auto_equip)
        )
        if not fighter.action_cards:
            return self._texts.no_weapon
        fight.catch_up()  # they enter now, not at the last step
        if (refusal := self._refusal(fight, viewer)) is not None:
            return refusal
        fight.entries[viewer.id] = _Entry(
            viewer=viewer, fighter=fighter, redemption_id=event.redemption_id
        )
        if fight.running is not None:
            fight.running.combat.join(fighter, VIEWERS)
        self.switch_actions()
        logger.info("%s joins the fight against %s", viewer.display_name, fight.boss.name)
        await self._show(fight)
        return None

    def _refusal(self, fight: _BossFight, viewer: Viewer) -> str | None:
        if fight.over or (fight.running is not None and fight.running.combat.ended):
            return self._texts.no_fight
        if viewer.id in fight.entries:
            return self._texts.already_joined
        return self._texts.full if self._is_full(fight) else None

    def _is_full(self, fight: _BossFight) -> bool:
        return len(fight.entries) >= self._settings.max_fighters

    # --- The overlay ---

    async def _show(self, fight: _BossFight) -> None:
        """Show what has changed."""
        if fight.over:
            return  # its end is shown
        if fight.running is not None:
            running = fight.running
            await fight.show.show_fight(running.combat, started=running.started, team=fight.team)
        else:
            await fight.show.show_sign_up(fight.team)

    async def _perform(self, fight: _BossFight) -> None:
        """Wait for the stage, and keep it until the result was shown. The fight itself goes on
        meanwhile, in :meth:`_run`."""
        overlay = self._settings.overlay
        buffer_ms = self._ctx.feature.config.overlays[OVERLAY].buffer_ms
        try:
            async with self._ctx.stage(OVERLAY, self._texts.on_stage.format(boss=fight.boss.name)):
                try:
                    await fight.show.enter()
                    await fight.ended.wait()
                    await self._sleep(overlay.outro_ms / 1000)
                finally:
                    await fight.show.leave()
                await self._sleep((buffer_ms + overlay.fade_ms) / 1000)
        finally:
            if not fight.over:  # the streamer has cancelled it on the stage
                fight.cancelled = True

    @staticmethod
    def _release(fight: _BossFight, performing: asyncio.Task[None]) -> None:
        """Nothing more happens: the stage isn't needed for longer than the result is shown."""
        fight.ended.set()
        if not fight.show.on_stage:
            performing.cancel()  # nobody has seen anything of it

    async def _show_end(
        self, fight: _BossFight, outcome: Outcome, performing: asyncio.Task[None]
    ) -> None:
        """Returns when the stage is free again."""
        await fight.show.end(outcome)
        self._release(fight, performing)
        await asyncio.wait({performing})

    # --- The fight, from sign-up to result ---

    async def _run_to_end(self, fight: _BossFight) -> None:
        await self._run(fight)
        if self.on_end is not None:
            self.on_end(not fight.cancelled)

    async def _run(self, fight: _BossFight) -> None:
        texts, boss = self._texts, fight.boss.name
        performing = self._ctx.spawn(self._perform(fight), name="boss_fight_show")
        try:
            seconds = self._settings.sign_up_seconds
            await self._replies.say(texts.sign_up.format(boss=boss, seconds=seconds))
            while (left := seconds - fight.watch.time) > 0 and not fight.start_now:
                await self._step(fight, left)
            if not fight.show.on_stage:
                fight.waiting = True
                await self._replies.say(texts.waiting.format(boss=boss))
                while not fight.show.on_stage:
                    await self._step(fight)
            running = await self._start(fight)
            if running is None:
                await self._replies.say(texts.nobody.format(boss=boss))
                await self._show_end(fight, "nobody", performing)
                return
            await self._show(fight)
            while not running.combat.ended:
                await self._step(fight)
                fight.catch_up()
                await self._show(fight)
            result = running.combat.result()
            await self._record(fight, running, result)
            await self._finish(fight, result)
            await self._show_end(fight, _outcome(result), performing)
        except _Cancelled:
            logger.info("The fight against %s is cancelled", boss)
            await self._call_off(fight)
            await self._show_end(fight, "cancelled", performing)
        except Exception:
            await self._call_off(fight)
            raise  # logged by the context
        finally:
            fight.over = True
            self._release(fight, performing)
            self._fight = None
            self.switch_actions()
            self._duels.resume()

    async def _step(self, fight: _BossFight, at_most: float = math.inf) -> None:
        """Let a little time pass, so that whatever the streamer does counts soon."""
        await self._sleep(min(self._settings.step_ms / 1000, at_most))
        fight.check()

    async def _call_off(self, fight: _BossFight) -> None:
        self._close(fight)
        await fight.show.end("cancelled")
        for entry in fight.entries.values():
            await self._refund(entry.redemption_id)
        await self._replies.say(self._texts.cancelled.format(boss=fight.boss.name))

    async def _start(self, fight: _BossFight) -> _Running | None:
        """Start with everybody who signed up. ``None``: nobody can fight."""

        def read(db: sqlite3.Connection, viewers: list[Viewer]) -> dict[str, Combatant]:
            return {v.id: read_fighter(db, self._game, v.id, v.display_name) for v in viewers}

        fighters: dict[str, Combatant] = {}
        # Again for those who sign up while the others are being read.
        while new := [e.viewer for e in fight.entries.values() if e.viewer.id not in fighters]:
            fighters |= await self._storage.run(partial(read, viewers=new))
        fight.check()
        unarmed = [e for i, e in fight.entries.items() if not fighters[i].action_cards]
        for entry in unarmed:  # they unequipped their cards since; they may join again
            del fight.entries[entry.viewer.id]
        for i, entry in fight.entries.items():
            fight.entries[i] = replace(entry, fighter=fighters[i])
        team = fight.team
        if team:
            seed = self._rng.randrange(2**31)
            combat = Combat(
                [[*team, *fight.allies], [fight.boss]], self._rules, random.Random(seed)
            )
            fight.running = _Running(combat=combat, seed=seed, started=fight.watch.time)
            self.switch_actions()
            logger.info(
                "The fight against %s starts with %d fighters",
                fight.boss.name,
                len(team),
                extra=log_fields(seed=seed),
            )
        else:
            self._close(fight)
        # In the background: the fight must not wait for Twitch.
        self._ctx.spawn(self._announce_start(fight, len(team), unarmed), name="boss_fight_start")
        return fight.running

    async def _announce_start(
        self, fight: _BossFight, fighters: int, unarmed: list[_Entry]
    ) -> None:
        if fighters:
            await self._replies.say(
                self._texts.started.format(boss=fight.boss.name, fighters=fighters)
            )
        for entry in unarmed:
            await self._refund(entry.redemption_id)
            await self._replies.say(self._texts.no_weapon.format(viewer=entry.viewer.display_name))

    async def _record(self, fight: _BossFight, running: _Running, result: CombatResult) -> None:
        """Before anything is announced or fulfilled: if this fails, the fight is cancelled."""
        self._close(fight)
        joined = {join.fighter.id: join.t for join in running.combat.inputs}
        boss_health, boss_max_health = running.combat.health()[fight.boss.id]
        record = store.BossFightRecord(
            fought_at=datetime.now(UTC).isoformat(timespec="seconds"),
            seed=running.seed,
            boss=fight.boss.character.id,
            outcome=_outcome(result),
            duration=result.duration,
            boss_health=boss_health,
            boss_max_health=boss_max_health,
            fighters=tuple(
                store.BossFighterRecord(
                    player_id=fighter.id,
                    character=fighter.character.id,
                    joined_at=joined.get(fighter.id, 0),
                    health=result.health[fighter.id],
                    burned=result.burned[fighter.id],
                )
                for fighter in fight.team
            ),
        )
        await self._storage.run(partial(store.record_boss_fight, fight=record))

    async def _finish(self, fight: _BossFight, result: CombatResult) -> None:
        winner = {None: "draw", VIEWERS: "the viewers win", BOSS: "the boss wins"}[result.winner]
        logger.info(
            "The fight against %s is over: %s",
            fight.boss.name,
            winner,
            extra=log_fields(duration=result.duration, fighters=len(fight.entries)),
        )
        await self._replies.say(self._result_text(fight, result))
        for entry in fight.entries.values():
            if entry.redemption_id in self._held:
                self._held.remove(entry.redemption_id)
                await self._replies.fulfill(entry.redemption_id)

    def _close(self, fight: _BossFight) -> None:
        fight.over = True
        self.switch_actions()

    def _result_text(self, fight: _BossFight, result: CombatResult) -> str:
        boss, fighters = fight.boss.name, len(fight.entries)
        match _outcome(result):
            case "won":
                names = [f.name for f in fight.team if result.health[f.id] > 0]
                survivors = self._game.texts.separator.join(names)
                return self._texts.won.format(boss=boss, survivors=survivors, fighters=fighters)
            case "lost":
                return self._texts.lost.format(boss=boss, fighters=fighters)
            case "time_up":
                return self._texts.time_up.format(boss=boss, fighters=fighters)
            case "draw":
                return self._texts.draw.format(boss=boss, fighters=fighters)

    async def _refund(self, redemption_id: str | None) -> None:
        """Refund it, unless it was completed already."""
        if redemption_id in self._held:
            self._held.remove(redemption_id)
            await self._replies.refund(redemption_id)


def _outcome(result: CombatResult) -> store.BossFightOutcome:
    if result.winner is None:
        return "draw"
    if result.winner == VIEWERS:
        return "won"
    end = result.timeline[-1]
    is_late = isinstance(end, CombatEnded) and end.reason == "time_limit"
    return "time_up" if is_late else "lost"
