"""The settings of boss fights: the limits and the texts. Who fights is set up in the admin area,
see :mod:`.setup`."""

from typing import Literal, Self, cast

from pydantic import Field, model_validator

from tg_feature_cards.combat_overlay.description import ViewName
from tg_feature_cards.domain import StrictModel, known_placeholders


class BossFightTexts(StrictModel):
    """Chat texts of boss fights. ``{placeholders}`` are filled in."""

    sign_up: str = (
        "🐲 {boss} appears! Join the fight with the channel point reward. "
        "It starts in {seconds} seconds. There are no duels until it is over."
    )
    nobody: str = "Nobody dares to fight {boss}."
    """Sign-up is over and nobody can fight."""
    waiting: str = "The fight against {boss} starts as soon as the current show is over."
    """Sign-up is over, but something else has the stage, e.g. the last duels. Viewers can still
    sign up."""
    started: str = "⚔️ The fight against {boss} begins! Fighters: {fighters}. You can still join."
    won: str = "🏆 {boss} is defeated! Still standing: {survivors}."
    lost: str = "💀 {boss} has defeated all {fighters} fighters."
    time_up: str = "⏳ Time is up: {boss} got away."
    draw: str = "💥 {boss} is defeated, but nobody is left to celebrate."
    cancelled: str = "The fight against {boss} is cancelled. Everybody gets their points back."
    no_fight: str = "{viewer}, there is no boss fight you could join right now."
    already_joined: str = "{viewer}, you can join a boss fight only once."
    full: str = "{viewer}, this boss fight is full."
    no_weapon: str = "{viewer}, you need a weapon or another action card equipped to fight."
    on_stage: str = "Boss fight: {boss}"
    """What the manager calls it on the stage. Viewers don't see it."""

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.sign_up.format(boss="b", seconds=1)
            self.nobody.format(boss="b")
            self.waiting.format(boss="b")
            self.started.format(boss="b", fighters=1)
            self.won.format(boss="b", survivors="s", fighters=1)
            self.lost.format(boss="b", fighters=1)
            self.time_up.format(boss="b", fighters=1)
            self.draw.format(boss="b", fighters=1)
            self.cancelled.format(boss="b")
            self.on_stage.format(boss="b")
            for text in (self.no_fight, self.already_joined, self.full, self.no_weapon):
                text.format(viewer="v")
        return self


class BossFightOverlayTexts(StrictModel):
    """What the overlay says during a boss fight. ``{placeholders}`` are filled in."""

    sign_up: str = "Join the fight with your channel points!"
    fight: str = "Fight!"
    paused: str = "Paused"
    fighters: str = "{fighters} / {places} fighters"
    """How many viewers fight. Allies don't count."""
    ally: str = "Ally"
    """Written on the allies the streamer has added."""
    won: str = "{boss} is defeated!"
    lost: str = "{boss} wins!"
    time_up: str = "Time is up: {boss} got away!"
    draw: str = "Nobody is left standing!"
    nobody: str = "Nobody dares to fight {boss}"
    cancelled: str = "The fight is cancelled"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.fighters.format(fighters=1, places=1)
            for name in type(self).model_fields.keys() - {"fighters"}:
                getattr(self, name).format(boss="b")
        return self


class BossFightOverlaySettings(StrictModel):
    """How the overlay shows a boss fight. What it looks like is up to its view."""

    view: ViewName = "boss_fight"
    """The script that draws it: ``assets/overlays/views/<view>.js``, or one of yours in
    ``assets/cards/overlays/views/``."""
    detailed_fighters: int = Field(default=10, ge=0)
    """How many fighters are shown with their picture and health; the others are compact."""
    outro_ms: int = Field(default=6000, ge=0)
    """How long the result is shown."""
    fade_ms: int = Field(default=500, ge=0)
    """How long it takes to disappear after that. The next show begins when it is gone."""
    texts: BossFightOverlayTexts = BossFightOverlayTexts()


class BossFightSceneSettings(StrictModel):
    """Boss fights that open, pause and continue with the scene of the streaming software."""

    names: tuple[str, ...] = ()
    """Scenes (exact, case-sensitive) a boss fight belongs to. Entering one opens a fight, leaving
    them pauses it, coming back continues it. Empty: scenes change nothing. Each of them also
    needs a scenario that offers ``cards.join_boss_fight``."""
    next_fight: Literal["on_entry", "on_entry_after_break", "repeat"] = "on_entry"
    """When there is a new fight after one has ended. ``on_entry``: whenever such a scene is
    entered. ``on_entry_after_break``: the same, but not within ``break_seconds``. ``repeat``:
    also without leaving the scene, every time ``break_seconds`` are over."""
    break_seconds: float = Field(default=300, ge=0)
    """Time after the end of a fight, for ``next_fight``. ``on_entry`` ignores it."""
    cancel_after_seconds: float | None = Field(default=None, gt=0)
    """Cancel and refund a fight if the streamer stays away this long. Not set: it stays paused
    until they come back. There are no duels meanwhile."""


class BossFightSettings(StrictModel):
    sign_up_seconds: int = Field(default=60, ge=1)
    """How long viewers can sign up before the fight starts."""
    time_limit: float = Field(default=300, gt=0)
    """Seconds the fight may take. If the boss is still alive then, it has won."""
    max_fighters: int = Field(default=30, ge=1)
    """Most viewers in one fight, those who died included."""
    max_allies: int = Field(default=3, ge=0)
    """Most allies the streamer can put on the viewers' side. They take no viewer's place."""
    step_ms: int = Field(default=200, ge=20, le=1000)
    """How often the running fight is brought up to the current time, in milliseconds."""
    admin_history: int = Field(default=50, ge=1, le=1000)
    """Latest boss fights of a player the admin area lists."""
    scenes: BossFightSceneSettings = BossFightSceneSettings()
    overlay: BossFightOverlaySettings = BossFightOverlaySettings()
    texts: BossFightTexts = BossFightTexts()

    @model_validator(mode="before")
    @classmethod
    def _who_fights_is_no_setting(cls, data: object) -> object:
        if isinstance(data, dict) and (moved := [k for k in ("boss", "loadout") if k in data]):
            raise ValueError(
                f"{', '.join(moved)}: the boss is chosen on the Boss fight page of the admin area "
                "now. Remove this, see "
                "features/cards/docs/duels-and-boss-fights.md#moving-an-old-boss"
            )
        return cast(object, data)
