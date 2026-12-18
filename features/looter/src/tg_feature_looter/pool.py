"""The item pool and the weighted roll.

A roll has two steps, so streamers can think in rarities ("1 in 100 chests is legendary"):

1. Pick a rarity, weighted by the rarities' ``weight``.
2. Pick an item of that rarity, weighted by the items' ``weight`` (default 1: all equal).
"""

import random

from pydantic import BaseModel, ConfigDict, Field


class Rarity(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    name: str = Field(min_length=1)
    """Shown to viewers, e.g. "Legendary"."""
    weight: float = Field(ge=0)
    """Relative chance. 0 disables the rarity."""
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")


class Item(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    """Stable key stored in inventories. Renaming ``name`` keeps inventories intact."""
    name: str = Field(min_length=1, max_length=60)
    rarity: str
    weight: float = Field(default=1, gt=0)
    """Relative chance within its rarity."""
    image: str | None = None
    """Image for the overlay, relative to the feature's assets folder."""


def roll(rarities: dict[str, Rarity], items: list[Item], rng: random.Random) -> Item:
    """One weighted roll. Assumes a validated pool (every active rarity has items)."""
    active = [(key, r) for key, r in rarities.items() if r.weight > 0]
    [rarity] = rng.choices([key for key, _ in active], weights=[r.weight for _, r in active])
    candidates = [item for item in items if item.rarity == rarity]
    [item] = rng.choices(candidates, weights=[item.weight for item in candidates])
    return item
