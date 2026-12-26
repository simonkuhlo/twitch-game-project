"""Chat replies: texts from config, shortened to fit a Twitch chat message."""

from typing import Self

from pydantic import model_validator

from tg_feature_cards.domain import (
    ActionCard,
    Availability,
    CardKind,
    Catalog,
    Character,
    Loadout,
    StrictModel,
    known_placeholders,
)

CHAT_MESSAGE_LIMIT = 500
"""Twitch rejects longer chat messages."""


def fit_chat_message(text: str) -> str:
    """Cut a text that is too long for Twitch, marking the cut with ``…``."""
    return text if len(text) <= CHAT_MESSAGE_LIMIT else text[: CHAT_MESSAGE_LIMIT - 1] + "…"


class KindNames(StrictModel):
    """How card kinds are called in texts and the overlay."""

    weapon: str = "Weapon"
    action: str = "Action"
    passive: str = "Passive"
    consumable: str = "Consumable"
    character: str = "Character"
    boss: str = "Boss"

    def of(self, kind: CardKind) -> str:
        match kind:
            case "weapon":
                return self.weapon
            case "action":
                return self.action
            case "passive":
                return self.passive
            case "consumable":
                return self.consumable
            case "character":
                return self.character
            case "boss":
                return self.boss


class ConditionTexts(StrictModel):
    """What a card face says about when an action card can be used. ``{placeholders}`` are
    filled in."""

    health_below: str = "Below {percent}% health"
    max_uses: str = "At most {uses}x per fight"
    initial_cooldown: str = "Ready after {seconds}s"

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.health_below.format(percent=1)
            self.max_uses.format(uses=1)
            self.initial_cooldown.format(seconds=1)
        return self

    def of(self, card: ActionCard) -> list[str]:
        """The conditions the card has, one text each."""
        found: list[str] = []
        if card.health_below is not None:
            found.append(self.health_below.format(percent=f"{card.health_below:g}"))
        if card.max_uses is not None:
            found.append(self.max_uses.format(uses=card.max_uses))
        if card.initial_cooldown > 0:
            found.append(self.initial_cooldown.format(seconds=f"{card.initial_cooldown:g}"))
        return found


class RestrictionNames(StrictModel):
    """What is written on cards that players can't use."""

    trophy: str = "Trophy"
    """Cards that can be owned, but not equipped or played."""
    unobtainable: str = "Unobtainable"
    """Cards players can't get. Mostly seen in the admin area."""

    def of(self, availability: Availability) -> str | None:
        match availability:
            case "normal":
                return None
            case "trophy":
                return self.trophy
            case "unobtainable":
                return self.unobtainable


class ChatTexts(StrictModel):
    """Chat replies. ``{placeholders}`` are filled in."""

    player_page: str = "{viewer}, manage your cards here: {url}"
    """Reply to the inventory command: a link to the player page."""
    player_page_unavailable: str = "{viewer}, the player page is not running right now."
    """Reply to the inventory command when no player page URL is available."""
    not_set_up: str = "The card game isn't set up yet."
    """Reply to every command, and shown on the player page, while no enabled collection has
    a character."""
    separator: str = ", "
    """Between cards in a list."""
    loadout: str = "{viewer} plays {character}: {slots}"
    """Reply to the loadout command."""
    slot: str = "{slot}: {cards}"
    """One slot group in the loadout reply."""
    slot_separator: str = " | "
    empty_slot: str = "-"
    """Shown for a slot group without cards."""
    kinds: KindNames = KindNames()
    restrictions: RestrictionNames = RestrictionNames()
    conditions: ConditionTexts = ConditionTexts()

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        with known_placeholders():
            self.player_page.format(viewer="v", url="https://example.test")
            self.player_page_unavailable.format(viewer="v")
            self.loadout.format(viewer="v", character="c", slots="s")
            self.slot.format(slot="s", cards="c")
        return self


def format_player_page(texts: ChatTexts, viewer: str, url: str) -> str:
    """The player page link reply."""
    text = texts.player_page.format(viewer=viewer, url=url)
    return fit_chat_message(text)


def format_player_page_unavailable(texts: ChatTexts, viewer: str) -> str:
    """Reply when the player page link can't be built."""
    text = texts.player_page_unavailable.format(viewer=viewer)
    return fit_chat_message(text)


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
    return fit_chat_message(text)
