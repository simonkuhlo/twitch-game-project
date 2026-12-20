"""Chat replies: texts from config, shortened to fit a Twitch chat message."""

from collections.abc import Callable, Mapping, Sequence
from typing import Self

from pydantic import model_validator

from tg_feature_cards.domain import CardKind, Catalog, Character, Loadout, StrictModel

CHAT_MESSAGE_LIMIT = 500
"""Twitch rejects longer chat messages."""


class KindNames(StrictModel):
    """How card kinds are called in texts and the overlay."""

    weapon: str = "Weapon"
    trait: str = "Trait"
    burn_trait: str = "Burn trait"
    character: str = "Character"

    def of(self, kind: CardKind) -> str:
        match kind:
            case "weapon":
                return self.weapon
            case "trait":
                return self.trait
            case "burn_trait":
                return self.burn_trait
            case "character":
                return self.character


class ChatTexts(StrictModel):
    """Chat replies. ``{placeholders}`` are filled in."""

    collection: str = "{viewer}'s cards: {cards}"
    """Reply to the collection command."""
    collection_empty: str = "{viewer} has no cards yet. Open a pack!"
    card: str = "{name}"
    """One card in a list. Also available: {rarity}, {kind}, {count}."""
    stacked_card: str = "{count}x {name}"
    """A card owned more than once."""
    separator: str = ", "
    more: str = " and {count} more"
    """Appended when the list doesn't fit into one chat message."""
    loadout: str = "{viewer} plays {character}: {slots}"
    """Reply to the loadout command."""
    slot: str = "{slot}: {cards}"
    """One slot group in the loadout reply."""
    slot_separator: str = " | "
    empty_slot: str = "-"
    """Shown for a slot group without cards."""
    kinds: KindNames = KindNames()

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        # Format each text once with sample values, so a typo fails at startup, not in chat.
        card = {"name": "n", "rarity": "r", "kind": "k", "count": 1}
        try:
            self.collection.format(viewer="v", cards="c")
            self.collection_empty.format(viewer="v")
            self.card.format(**card)
            self.stacked_card.format(**card)
            self.more.format(count=3)
            self.loadout.format(viewer="v", character="c", slots="s")
            self.slot.format(slot="s", cards="c")
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
        return self


def format_collection(
    catalog: Catalog, texts: ChatTexts, viewer: str, owned: Mapping[str, int]
) -> str:
    """The collection reply: rarest cards first."""
    if not owned:
        return texts.collection_empty.format(viewer=viewer)
    known = [catalog.card_by_id[card_id] for card_id in owned if card_id in catalog.card_by_id]
    entries = [
        _card_text(catalog, texts, card.id, owned[card.id]) for card in catalog.by_rarity(known)
    ]
    # Cards no longer in the catalog are listed last, under their id.
    entries += [
        _card_text(catalog, texts, card_id, count)
        for card_id, count in sorted(owned.items())
        if card_id not in catalog.card_by_id
    ]
    return _fit(lambda listed: texts.collection.format(viewer=viewer, cards=listed), texts, entries)


def format_loadout(
    catalog: Catalog, texts: ChatTexts, viewer: str, character: Character, loadout: Loadout
) -> str:
    slots = texts.slot_separator.join(
        texts.slot.format(
            slot=group.name,
            cards=texts.separator.join(
                catalog.card_by_id[card_id].name for card_id in loadout.get(group.id, [])
            )
            or texts.empty_slot,
        )
        for group in character.slots
    )
    text = texts.loadout.format(viewer=viewer, character=character.name, slots=slots)
    return text if len(text) <= CHAT_MESSAGE_LIMIT else text[: CHAT_MESSAGE_LIMIT - 1] + "…"


def _card_text(catalog: Catalog, texts: ChatTexts, card_id: str, count: int) -> str:
    card = catalog.card_by_id.get(card_id)
    template = texts.card if count == 1 else texts.stacked_card
    if card is None:
        return template.format(name=card_id, rarity="", kind="", count=count)
    return template.format(
        name=card.name,
        rarity=catalog.rarities[card.rarity].name,
        kind=texts.kinds.of(card.kind),
        count=count,
    )


def _fit(render: Callable[[str], str], texts: ChatTexts, entries: Sequence[str]) -> str:
    """Drop entries from the end until the text fits into one chat message."""
    text = ""
    for shown in range(len(entries), 0, -1):
        hidden = len(entries) - shown
        listed = texts.separator.join(entries[:shown])
        if hidden:
            listed += texts.more.format(count=hidden)
        text = render(listed)
        if len(text) <= CHAT_MESSAGE_LIMIT:
            return text
    return text[: CHAT_MESSAGE_LIMIT - 1] + "…"
