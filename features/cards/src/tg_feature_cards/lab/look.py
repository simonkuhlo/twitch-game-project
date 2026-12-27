"""A look: the choices for the duel replay, and the template they make."""

import json
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from tg_feature_cards.domain import StrictModel
from tg_feature_cards.duels.replay import DATA_VERSION

PARTS = Path(__file__).parent / "look"
STANDARD = Path(__file__).parent.parent / "assets/cues/duel.html"
"""The look the game has without an exported one: ``template_of(Look())``."""


class Look(StrictModel):
    """The defaults are the standard look. An option with a fixed set of choices has one file
    ``look/<option>-<choice>.css`` for each."""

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


STYLED = (
    "layout",
    "activation",
    "action_rate",
    "weapon_progress",
    "shots",
    "melee",
    "intro",
    "result",
)
"""The options with a style file per choice, in the order the files are put together: a later
one may change what an earlier one says."""


class _Mark(BaseModel):
    """What the first line of an exported template says about it."""

    data_version: int
    look: Look


_MARK = re.compile(r"<!-- combat-lab (\{.*\}) -->")

_ABOUT = """\
<!--
  Cue "cards.duel": replays a fought duel. Made by the combat lab, which can open this file
  again (features/cards/docs/cues.md#combat-lab). Don't edit the game's own copy: change the
  parts in lab/look/ and export it again.

  The fight was simulated in advance; this template only shows it, in pure CSS: every change
  has its own {{ at_ms }}, used as an animation-delay. All placeholders:
  features/cards/docs/cues.md#cardsduel.
-->
"""


def template_of(look: Look) -> str:
    """The template of the ``duel`` cue with this look, in one file."""
    mark = _Mark(data_version=DATA_VERSION, look=look).model_dump(mode="json")
    choices = look.model_dump()
    names = ["base", *(f"{option}-{choices[option]}" for option in STYLED)]
    files = [PARTS / f"{name}.css" for name in names]  # look-ok: named after the choices
    styles = "\n".join(file.read_text(encoding="utf-8") for file in files)
    markup = (PARTS / "duel.html").read_text(encoding="utf-8")
    for option in ("layout", "corner", "activation"):
        markup = markup.replace(f"[[{option}]]", choices[option])
    for option in ("scale", "gap"):
        markup = markup.replace(f"[[{option}]]", f"{choices[option]:g}")
    return f"<!-- combat-lab {json.dumps(mark)} -->\n{_ABOUT}<style>\n{styles}</style>\n{markup}"


def look_of(template: str) -> Look | None:
    """The look an exported template was made with. ``None`` if the lab didn't make it, or
    made it with choices that no longer exist."""
    mark = _MARK.search(template)
    if mark is None:
        return None
    try:
        return _Mark.model_validate_json(mark[1]).look
    except ValidationError:
        return None
