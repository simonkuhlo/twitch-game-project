"""The looter's settings and action handlers."""

import random
from functools import partial
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from tg_contracts import ActionTriggered, CompleteRedemption, SendChatMessage
from tg_feature_looter.inventory import MIGRATIONS, add_item, items_of
from tg_feature_looter.pool import Item, Rarity, roll
from tg_runtime import FeatureContext

CHAT_MESSAGE_LIMIT = 500
"""Twitch rejects longer chat messages."""


class InventoryTexts(BaseModel):
    """Chat replies of ``looter.show_inventory``. ``{placeholders}`` are filled in."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    reply: str = "{viewer}'s inventory: {items}"
    empty: str = "{viewer} hasn't found anything yet. Open a chest!"
    item: str = "{name}"
    stacked_item: str = "{count}x {name}"
    separator: str = ", "
    more: str = " and {count} more"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        # Format each text once with sample values, so a typo fails at startup, not in chat.
        try:
            self.reply.format(viewer="v", items="i")
            self.empty.format(viewer="v")
            self.item.format(name="n", count=1, rarity="r")
            self.stacked_item.format(name="n", count=2, rarity="r")
            self.more.format(count=3)
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
        return self


class LooterSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    rarities: dict[str, Rarity]
    """Rarity key → rarity, listed from most common to rarest."""
    items: list[Item] = Field(min_length=1)
    default_image: str = "images/chest.svg"
    """Overlay image for items without their own ``image``."""
    inventory: InventoryTexts = InventoryTexts()

    @model_validator(mode="after")
    def _pool_is_consistent(self) -> Self:
        ids = [item.id for item in self.items]
        if duplicates := sorted({i for i in ids if ids.count(i) > 1}):
            raise ValueError(f"item ids must be unique: {', '.join(duplicates)}")
        for item in self.items:
            if item.rarity not in self.rarities:
                raise ValueError(f"item {item.id!r} has unknown rarity {item.rarity!r}")
        if not any(r.weight > 0 for r in self.rarities.values()):
            raise ValueError("at least one rarity needs a weight above 0")
        for key, rarity in self.rarities.items():
            if rarity.weight > 0 and not any(item.rarity == key for item in self.items):
                raise ValueError(f"rarity {key!r} has a weight but no items")
        return self

    def roll(self, rng: random.Random) -> Item:
        return roll(self.rarities, self.items, rng)


def format_inventory(settings: LooterSettings, viewer: str, counts: dict[str, int]) -> str:
    """The chat reply: rarest items first, shortened to fit a chat message."""
    texts = settings.inventory
    if not counts:
        return texts.empty.format(viewer=viewer)

    rank = {key: index for index, key in enumerate(settings.rarities)}
    known = {item.id: item for item in settings.items}

    def sort_key(item_id: str) -> tuple[int, int, str]:
        item = known.get(item_id)
        if item is None:  # no longer in the pool: list it last, under its id
            return (1, 0, item_id)
        return (0, -rank[item.rarity], item.name.casefold())

    entries: list[str] = []
    for item_id in sorted(counts, key=sort_key):
        item = known.get(item_id)
        name = item.name if item else item_id
        rarity = settings.rarities[item.rarity].name if item else ""
        count = counts[item_id]
        template = texts.item if count == 1 else texts.stacked_item
        entries.append(template.format(name=name, count=count, rarity=rarity))

    # Drop entries from the end until the reply fits into one chat message.
    text = ""
    for shown in range(len(entries), 0, -1):
        hidden = len(entries) - shown
        listed = texts.separator.join(entries[:shown])
        if hidden:
            listed += texts.more.format(count=hidden)
        text = texts.reply.format(viewer=viewer, items=listed)
        if len(text) <= CHAT_MESSAGE_LIMIT:
            return text
    return text[: CHAT_MESSAGE_LIMIT - 1] + "…"


def setup(ctx: FeatureContext[LooterSettings]) -> None:
    settings = ctx.settings
    storage = ctx.open_storage(MIGRATIONS)
    rng = random.Random()

    async def complete(event: ActionTriggered, outcome: Literal["fulfilled", "canceled"]) -> None:
        if event.redemption_id is not None:
            await ctx.publish(
                CompleteRedemption(redemption_id=event.redemption_id, outcome=outcome)
            )

    async def open_chest(event: ActionTriggered) -> None:
        item = settings.roll(rng)
        try:
            await storage.run(partial(add_item, viewer=event.viewer, item_id=item.id))
        except Exception:
            await complete(event, "canceled")  # the viewer gets their points back
            raise
        rarity = settings.rarities[item.rarity]
        await ctx.play_cue(
            "item_found",
            viewer=event.viewer.display_name,
            item=item.name,
            rarity=rarity.name,
            color=rarity.color,
            image=item.image or settings.default_image,
        )
        await complete(event, "fulfilled")

    async def show_inventory(event: ActionTriggered) -> None:
        counts = await storage.run(partial(items_of, viewer_id=event.viewer.id))
        text = format_inventory(settings, event.viewer.display_name, counts)
        await ctx.publish(SendChatMessage(text=text, reply_to_message_id=event.chat_message_id))

    ctx.action("open_chest", open_chest)
    ctx.action("show_inventory", show_inventory)
