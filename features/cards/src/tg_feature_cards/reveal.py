"""An opened pack → the data of the ``pack_opened`` cue."""

from collections.abc import Sequence
from itertools import batched

from pydantic import JsonValue

from tg_feature_cards.domain import ActionCard, Card, Character, Pack, WeaponCard, is_equipable
from tg_feature_cards.settings import CardsGame


def reveal_data(
    settings: CardsGame, viewer: str, pack: Pack, cards: Sequence[Card]
) -> dict[str, JsonValue]:
    """The ``pack_opened`` cue's data. Its pages are shown one after another."""
    shown: list[JsonValue] = [
        {
            "name": card.name,
            "kind": card.kind,
            "kind_name": settings.texts.kinds.of(card.kind),
            "rarity": settings.rarities[card.rarity].name,
            "color": settings.rarities[card.rarity].color,
            "image": settings.image_of(card),
            "description": card.description,
            "passive": (
                {"name": card.passive.name, "description": card.passive.description}
                if isinstance(card, ActionCard | Character) and card.passive
                else None
            ),
            "size": card.size if is_equipable(card) else None,
            "action": (
                {
                    "cycle_time": card.cycle_time,
                    "conditions": list[JsonValue](settings.texts.conditions.of(card)),
                }
                if isinstance(card, ActionCard)
                else None
            ),
            "weapon": (
                {
                    "weapon_type": card.weapon_type,
                    "fire_mode": card.fire_mode,
                    "damage": card.damage,
                    "accuracy": card.accuracy,
                    "reload_time": card.reload_time,
                    "max_loaded_ammo": card.max_loaded_ammo,
                    "crit_multiplier": card.crit_multiplier,
                }
                if isinstance(card, WeaponCard)
                else None
            ),
            "character": (
                {
                    "stats": card.stats.model_dump(),
                    "slots": [{"name": g.name, "amount": g.amount} for g in card.slots],
                }
                if isinstance(card, Character)
                else None
            ),
        }
        for card in cards
    ]
    pages: list[JsonValue] = [
        {"cards": list(page)}
        for page in batched(shown, settings.reveal.cards_per_page, strict=False)
    ]
    return {
        "viewer": viewer,
        "pack": pack.name,
        "pack_image": pack.image or settings.images.pack,
        "count": len(cards),
        "page_ms": settings.reveal.page_ms,
        "page_count": len(pages),
        "variant": settings.reveal.card_variant,
        "pages": pages,
    }
