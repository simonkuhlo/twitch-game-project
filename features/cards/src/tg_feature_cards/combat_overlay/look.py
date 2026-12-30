"""What the ``duel`` view looks like, as settings."""

from typing import Literal

from pydantic import Field

from tg_feature_cards.domain import StrictModel


class DuelLook(StrictModel):
    """The defaults are the standard look. For an option with a fixed set of choices, each has a
    style file ``assets/overlays/views/duel/<option>-<choice>.css``."""

    layout: Literal["compact", "full", "corner"] = "compact"
    """``compact``: a wide box at the bottom. ``full``: the whole screen, fighters far apart.
    ``corner``: a small box in a corner of the screen."""
    corner: Literal["bottom-right", "bottom-left", "top-right", "top-left"] = "bottom-right"
    """Which corner the ``corner`` layout uses."""
    scale: float = Field(default=1, ge=0.5, le=1.5)
    """Size of everything. In the ``full`` layout the fighters stay where they are and only
    they and the effects change size."""
    gap: float = Field(default=1, ge=0.5, le=2)
    """Distance between the two sides. It stops where the fighters would touch or leave the
    screen."""
    activation: Literal["cards", "loadout", "mixed"] = "mixed"
    """How used cards are shown. ``cards``: they flash on their fighter. ``loadout``: all
    equipped cards are always visible and light up. ``mixed``: action cards are always
    visible, others flash."""
    card_ms: int = Field(default=800, ge=100)
    """How long a flashing card is shown."""
    action_rate: Literal["around", "badge", "off"] = "around"
    """Where the time until a fighter's next action is shown."""
    weapon_progress: Literal["ring", "bar", "off"] = "ring"
    """How an action card shows that it is cycling or reloading."""
    shots: Literal["tracer", "trail", "muzzle"] = "tracer"
    melee: Literal["slash", "lunge", "swing"] = "slash"
    intro: Literal["fade", "entrance", "versus"] = "entrance"
    """How a fight starts, in the time ``intro_ms`` gives it."""
    result: Literal["banner", "spotlight", "stamp"] = "spotlight"
    """How it ends."""
