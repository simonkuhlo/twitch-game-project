"""What the combat overlay shows of a boss fight, from the sign-up to the result: the texts, who
stands where, and how far it is. The rest is the same for every fight
(:mod:`tg_feature_cards.combat_overlay`).
"""

from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from tg_feature_cards.combat_overlay.description import (
    FightView,
    Role,
    describe_event,
    describe_fighters,
)
from tg_feature_cards.combat_overlay.show import FightShow
from tg_feature_cards.combat_overlay.sprites import SPRITES_VIEW, held_images, sprite_of
from tg_feature_cards.domain.combat import Combat, Combatant
from tg_feature_cards.settings import CardsGame, CardsSettings
from tg_runtime import FeatureContext, Stopwatch

type Outcome = Literal["won", "lost", "time_up", "draw", "nobody", "cancelled"]


class BossFightShow:
    """One boss fight on the overlay."""

    def __init__(
        self,
        ctx: FeatureContext[CardsSettings],
        game: CardsGame,
        boss: Combatant,
        allies: Sequence[Combatant],
        watch: Stopwatch,
    ) -> None:
        """``watch``: started with the sign-up. All times are seconds on it."""
        self._game = game
        self._held = held_images(game.cards, game)
        self._settings = game.boss_fight
        self._boss = boss
        self._allies = allies
        self._watch = watch
        label = self._settings.overlay.texts.ally
        self._roles: dict[str, tuple[Role, str | None]] = {
            boss.id: ("boss", None),
            **{ally.id: ("ally", label) for ally in allies},
        }
        self._show = FightShow(ctx, watch, self._sign_up([]))

    @property
    def on_stage(self) -> bool:
        """Whether viewers see it."""
        return self._show.on_stage

    async def enter(self) -> None:
        await self._show.enter()

    async def leave(self) -> None:
        await self._show.leave()

    async def show_sign_up(self, team: Iterable[Combatant]) -> None:
        await self._show.update(self._sign_up(team))

    async def show_fight(
        self, combat: Combat, *, started: float, team: Iterable[Combatant]
    ) -> None:
        """The fight as it is now, and what has happened in it since the last call.
        ``started``: when combat time 0 was."""
        until = started + combat.rules.time_limit
        cards = self._game.card_by_id
        events = [
            describe_event(event, self._time(started + event.t), cards, self._held)
            for event in combat.take_events()
        ]
        await self._show.update(
            self._view("fight", until, team, combat.health()),
            [event for event in events if event is not None],
        )

    async def end(self, outcome: Outcome) -> None:
        """Show how it ended."""
        headline: str = getattr(self._settings.overlay.texts, outcome)
        over = {
            "phase": "over",
            "outcome": outcome,
            "headline": headline.format(boss=self._boss.name),
            "time": self._time(self._watch.time),
            "until": None,
            "paused": False,
        }
        await self._show.update(self._show.now.model_copy(update=over))

    def _sign_up(self, team: Iterable[Combatant]) -> FightView:
        return self._view("sign_up", self._settings.sign_up_seconds, team, {})

    def _view(
        self,
        phase: Literal["sign_up", "fight"],
        until: float,
        team: Iterable[Combatant],
        health: Mapping[str, tuple[float, float]],
    ) -> FightView:
        """``health`` is empty before the fight."""
        overlay, viewers = self._settings.overlay, list(team)
        paused = not self._watch.running
        headline: str = overlay.texts.paused if paused else getattr(overlay.texts, phase)
        everybody = [*viewers, *self._allies, self._boss]
        return FightView(
            view=overlay.view,
            phase=phase,
            headline=headline.format(boss=self._boss.name),
            count=overlay.texts.fighters.format(
                fighters=len(viewers), places=self._settings.max_fighters
            ),
            paused=paused,
            time=self._time(self._watch.time),
            until=round(until, 3),
            fighters=describe_fighters(
                [[*viewers, *self._allies], [self._boss]],
                health,
                image_of={f.character.id: self._game.image_of(f.character) for f in everybody},
                sprites={f.id: sprite_of(f, self._game) for f in everybody},
                roles=self._roles,
            ),
            detailed_fighters=overlay.detailed_fighters,
            fade_ms=overlay.fade_ms,
            look=self._game.sprites.look.model_dump(mode="json")
            if overlay.view == SPRITES_VIEW
            else None,
        )

    def _time(self, time: float) -> float:
        """Rounded, but never later than now: while paused, the page's clock stops exactly there
        and would never reach a later time."""
        return min(round(time, 3), self._watch.time)
