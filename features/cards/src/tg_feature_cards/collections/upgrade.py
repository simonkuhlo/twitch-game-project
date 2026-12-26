"""Reads collections written before action cards came (#331), when some things had other names.

A file is only converted in memory; saving the collection writes the new names. What isn't
shaped like a collection stays as it is: validation says what is wrong with it.
"""

from collections.abc import Callable, Mapping
from typing import Any, cast

_KINDS = {"trait": "passive", "burn_trait": "consumable"}
"""Old card kind → new one."""
_KEYS = {"action_type": "fire_mode", "action_types": "fire_modes"}
"""Old key → new one: of the collection, a weapon, or a weapon filter in a rule or effect."""


def upgrade(raw: Mapping[str, Any]) -> dict[str, Any]:
    """The content of a ``collection.toml`` with today's names."""
    collection = _renamed(raw)
    if "cards" in collection:
        collection["cards"] = _each(collection["cards"], _card)
    if "packs" in collection:
        collection["packs"] = _each(collection["packs"], _with_kinds)
    return collection


def _card(card: dict[str, Any]) -> dict[str, Any]:
    card = _renamed(card)
    kind = card.get("kind")
    if isinstance(kind, str):
        card["kind"] = _KINDS.get(kind, kind)
    if "slots" in card:
        card["slots"] = _each(card["slots"], _with_kinds)
    if "rules" in card:
        card["rules"] = _each(card["rules"], _rule)
    passive = card.get("passive")
    if isinstance(passive, dict) and "rules" in passive:
        table = cast(dict[str, Any], passive)
        card["passive"] = table | {"rules": _each(table["rules"], _rule)}
    return card


def _rule(rule: dict[str, Any]) -> dict[str, Any]:
    rule = _renamed(rule)
    if "effects" in rule:
        rule["effects"] = _each(rule["effects"], _renamed)
    return rule


def _with_kinds(item: dict[str, Any]) -> dict[str, Any]:
    """A pack or slot group: its ``kinds`` name card kinds."""
    kinds: object = item.get("kinds")
    if not isinstance(kinds, list):
        return item
    names = cast(list[object], kinds)
    return item | {"kinds": [_KINDS.get(k, k) if isinstance(k, str) else k for k in names]}


def _renamed(table: Mapping[str, Any]) -> dict[str, Any]:
    """With the new keys, in the same order. A new key that is there already counts."""
    return {
        _KEYS.get(key, key): value
        for key, value in table.items()
        if _KEYS.get(key, key) == key or _KEYS[key] not in table
    }


def _each(items: object, change: Callable[[dict[str, Any]], dict[str, Any]]) -> object:
    if not isinstance(items, list):
        return items
    entries = cast(list[object], items)
    return [
        change(cast(dict[str, Any], entry)) if isinstance(entry, dict) else entry
        for entry in entries
    ]
