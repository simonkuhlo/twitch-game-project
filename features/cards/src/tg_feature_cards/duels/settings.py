"""The settings of duels: matchmaking limits, lists, the replay's look and the chat texts."""

from typing import Literal, Self

from pydantic import Field, model_validator

from tg_feature_cards.combat_overlay.description import ViewName
from tg_feature_cards.combat_overlay.look import DuelLook
from tg_feature_cards.domain import StrictModel, known_placeholders


class ReplayTexts(StrictModel):
    """Texts shown in the replay. ``{placeholders}`` are filled in."""

    hit: str = "-{damage}"
    """The number over a fighter who takes damage."""
    heal: str = "+{amount}"
    """The number over a fighter who is healed."""
    win: str = "{winner} wins!"
    win_together: str = "{winners} win!"
    """If the winning side has several fighters."""
    draw: str = "Draw!"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.hit.format(damage=1)
            self.heal.format(amount=1)
            self.win.format(winner="w")
            self.win_together.format(winners="w, w")
            self.draw.format()
        return self


class ReplaySettings(StrictModel):
    """How the overlay replays a duel. The combat lab (:mod:`tg_feature_cards.lab`) tries it out."""

    speed: float = Field(default=1, gt=0)
    """Combat seconds per real second: 1 = real time, 2 = twice as fast."""
    max_seconds: float | None = Field(default=None, gt=0)
    """If set, longer fights are sped up so the fight part takes at most this long."""
    intro_ms: int = Field(default=1500, ge=0)
    """Shown before the fight starts."""
    outro_ms: int = Field(default=4000, ge=0)
    """Shown after the fight (the winner)."""
    fade_ms: int = Field(default=400, ge=0)
    """How long it takes to disappear after that. The next show begins when it is gone."""
    step_ms: int = Field(default=50, ge=10)
    """What happens within this time is sent to the overlay together."""
    usual_rate: Literal["card", "lasting"] = "card"
    """An action rate counts as fast or slow (green or red) if it is faster or slower than
    usual. Usual is what the character ``card`` says, or the ``lasting`` rate: with cards,
    but without temporary effects."""
    busy_below_ms: int = Field(default=500, ge=0)
    """Progress that starts over again and again faster than this stays full and shimmers
    instead of flickering. In real time, so after the replay speed. 0: never."""
    view: ViewName = "duel"
    """The script that draws it: ``assets/overlays/views/<view>.js``, or one of yours in
    ``assets/cards/overlays/views/``."""
    look: DuelLook = DuelLook()
    texts: ReplayTexts = ReplayTexts()

    def ms_per_second(self, combat_seconds: float) -> float:
        """Real milliseconds per second of combat for a fight of this length."""
        scale = 1000 / self.speed
        if self.max_seconds is not None and combat_seconds * scale > self.max_seconds * 1000:
            scale = self.max_seconds * 1000 / combat_seconds
        return scale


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
    no_weapon: str = "{viewer}: {player} needs a weapon or another card that deals damage."
    cooldown: str = "{viewer}, you can challenge again in {seconds} seconds."
    nothing_to_accept: str = "{viewer}, there is no challenge for you right now."
    declined: str = "{target} declined {challenger}'s challenge."
    busy: str = "{viewer}, the arena is full. Try again in a moment."
    paused: str = "{viewer}, there are no duels during a boss fight."
    starting: str = "⚔️ {a} vs {b}: the duel begins!"
    """Posted when the replay starts in the overlay."""
    on_stage: str = "Duel: {a} vs {b}"
    """What the manager calls it on the stage. Viewers don't see it."""
    preview_on_stage: str = "Duel preview: {a} vs {b}"
    """The same for a preview from the admin area."""
    won: str = "🏆 {winner} defeats {loser}!{burned}"
    draw: str = "{a} and {b} fight to a draw.{burned}"
    burned: str = " {player} used up {cards}."
    """Appended to ``won`` / ``draw`` once per player who used up consumables."""
    stats: str = "{player}: {wins} wins, {losses} losses, {draws} draws."
    leaderboard: str = "🏆 Top duelists: {entries}"
    leaderboard_entry: str = "{rank}. {player} ({wins}W/{losses}L)"
    leaderboard_empty: str = "No duels yet. Challenge someone with !duel!"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.challenge.format(challenger="c", target="t", timeout=1)
            self.open_challenge.format(challenger="c", timeout=1)
            self.unknown_player.format(viewer="v", target="t")
            self.self_challenge.format(viewer="v")
            self.no_weapon.format(viewer="v", player="p")
            self.cooldown.format(viewer="v", seconds=1)
            self.nothing_to_accept.format(viewer="v")
            self.declined.format(challenger="c", target="t")
            self.busy.format(viewer="v")
            self.paused.format(viewer="v")
            self.starting.format(a="a", b="b")
            self.on_stage.format(a="a", b="b")
            self.preview_on_stage.format(a="a", b="b")
            self.won.format(winner="w", loser="l", burned="")
            self.draw.format(a="a", b="b", burned="")
            self.burned.format(player="p", cards="c")
            self.stats.format(player="p", wins=1, losses=1, draws=1)
            self.leaderboard.format(entries="e")
            self.leaderboard_entry.format(rank=1, player="p", wins=1, losses=1, draws=1)
            self.leaderboard_empty.format()
        return self


class DuelSettings(StrictModel):
    challenge_timeout: int = Field(default=60, ge=5)
    """Seconds a challenge waits for an answer or a match."""
    cooldown: int = Field(default=60, ge=0)
    """Seconds a viewer waits between two challenges. Being matched with a waiting challenge
    counts as an answer: it is always possible."""
    max_waiting: int = Field(default=3, ge=0)
    """Replays that may wait while one plays. Accepting more is refused ("arena full")."""
    leaderboard_size: int = Field(default=5, ge=1, le=20)
    """Players listed by ``!leaderboard``."""
    page_history: int = Field(default=10, ge=0, le=100)
    """Latest duels a viewer sees on their cards page. 0: only the stats."""
    admin_history: int = Field(default=50, ge=1, le=1000)
    """Latest duels of a player the admin area lists."""
    replay: ReplaySettings = ReplaySettings()
    texts: DuelTexts = DuelTexts()
