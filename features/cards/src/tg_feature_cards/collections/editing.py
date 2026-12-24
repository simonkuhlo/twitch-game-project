"""The routes that save one part of a collection: a card, a pack, the rarities and types, or the
details. The rest of the file stays as it is, so admins who edit different parts don't get in
each other's way; whoever changes the same part gets ``stale``.

- ``PUT    /collections/{id}/cards/{card}``  ``{"item": {...}, "version": v}``: save the card;
  ``version`` ``null``: create it. The id is fixed once the card exists
- ``DELETE /collections/{id}/cards/{card}?version=v``
- the same with ``packs``
- ``PUT    /collections/{id}/rarities``  ``{"item": {...}, "version": v}``, see :class:`Lists`
- ``PUT    /collections/{id}/details``   the same, see :class:`Details`

``v`` is the part's entry in ``versions`` of ``GET /collections/{id}`` (:class:`PartVersions`).
Every change is checked with the whole collection, the settings and the rewards.
"""

import hashlib
import json
import logging
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal, cast

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, JsonValue, ValidationError

from tg_contracts import SettingsProblem
from tg_feature_cards.collections.admin import CollectionAdmin
from tg_feature_cards.domain import CARD_KINDS, Collection, StrictModel
from tg_runtime import ConfigError, CurrentAdmin, log_fields

logger = logging.getLogger(__name__)

type Items = Literal["cards", "packs"]
type Raw = dict[str, Any]


class Lists(StrictModel):
    """What cards and packs refer to."""

    rarities: dict[str, dict[str, JsonValue]]
    """From most common to rarest."""
    weapon_types: list[str]
    action_types: list[str]


class Details(StrictModel):
    name: str
    author: str = ""
    license: str = ""
    description: str = ""
    version: str = ""


class PartVersions(BaseModel):
    """Changes whenever the content of the part does, however the file is written."""

    cards: dict[str, str]
    packs: dict[str, str]
    rarities: str
    details: str


class ItemSave(BaseModel):
    item: dict[str, JsonValue]
    version: str | None
    """``null``: it is new."""


class ListsSave(BaseModel):
    item: Lists
    version: str


class DetailsSave(BaseModel):
    item: Details
    version: str


class CollectionSaved(BaseModel):
    outcome: Literal["saved", "invalid", "stale"]
    message: str = ""
    problems: list[SettingsProblem] = []
    """Paths are inside the saved part; empty: it concerns something else too."""


class Refused(Exception):
    def __init__(self, answer: CollectionSaved) -> None:
        super().__init__(answer.message)
        self.answer = answer


def part_versions(raw: Raw) -> PartVersions:
    return PartVersions(
        cards=_item_versions(raw, "cards"),
        packs=_item_versions(raw, "packs"),
        rarities=_lists_version(raw),
        details=_details_version(raw),
    )


def add_editing_routes(router: APIRouter, admin_: CollectionAdmin) -> None:
    async def save(
        collection_id: str,
        admin: str,
        what: str,
        change: Callable[[Raw], None],
        section: tuple[Items, str] | None = None,
    ) -> CollectionSaved:
        """Apply ``change`` to the file and write it if the result is valid. ``section``: the
        list and id of the item whose problems belong to the form."""
        admin_.existing(collection_id)
        settings = await admin_.saved_settings()
        triggers = await admin_.saved_triggers()
        # No await from here to the write, so no other save can come in between.
        library = admin_.library
        try:
            raw = library.raw(collection_id)
        except ConfigError as problem:
            raise HTTPException(409, f"Fix the file by hand first. {problem}") from None
        try:
            change(raw)
            edited = Collection.model_validate(raw)
            admin_.check(settings, triggers, collection_id, edited)
        except Refused as refused:
            return refused.answer
        except ValidationError as error:
            return CollectionSaved(
                outcome="invalid", message="Not saved:", problems=_problems(error, raw, section)
            )
        except ConfigError as error:
            return CollectionSaved(outcome="invalid", message=f"Not saved: {error}")
        library.save(collection_id, edited)
        logger.info(
            "Admin %s saved %s of collection %s",
            admin,
            what,
            collection_id,
            extra=log_fields(admin=admin, collection=collection_id),
        )
        return CollectionSaved(outcome="saved")

    @router.put("/collections/{collection_id}/rarities")
    async def save_lists(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: ListsSave, admin: CurrentAdmin
    ) -> CollectionSaved:
        def change(raw: Raw) -> None:
            if _lists_version(raw) != body.version:
                raise _stale("rarities and types")
            raw.update(body.item.model_dump(mode="json"))

        return await save(collection_id, admin.login, "the rarities and types", change)

    @router.put("/collections/{collection_id}/details")
    async def save_details(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: DetailsSave, admin: CurrentAdmin
    ) -> CollectionSaved:
        def change(raw: Raw) -> None:
            if _details_version(raw) != body.version:
                raise _stale("details")
            for key, value in body.item.model_dump().items():
                if value or key == "name":
                    raw[key] = value
                else:
                    raw.pop(key, None)

        return await save(collection_id, admin.login, "the details", change)

    @router.put("/collections/{collection_id}/{section}/{item_id}")
    async def save_item(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, section: Items, item_id: str, body: ItemSave, admin: CurrentAdmin
    ) -> CollectionSaved:
        what = section.removesuffix("s")

        def change(raw: Raw) -> None:
            items = _items(raw, section)
            index = _index(items, item_id)
            if body.item.get("id") != item_id:
                raise _refused("id", f"The id of a {what} can't be changed")
            if body.version is None:
                if index is not None:
                    raise _refused("id", f"There already is a {what} with this id")
                items.append(body.item)
            elif index is None or _version(items[index]) != body.version:
                raise _stale(what)
            else:
                items[index] = body.item
            raw[section] = items

        return await save(
            collection_id, admin.login, f"{what} {item_id}", change, (section, item_id)
        )

    @router.delete("/collections/{collection_id}/{section}/{item_id}")
    async def delete_item(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, section: Items, item_id: str, version: str, admin: CurrentAdmin
    ) -> CollectionSaved:
        what = section.removesuffix("s")

        def change(raw: Raw) -> None:
            items = _items(raw, section)
            index = _index(items, item_id)
            if index is None or _version(items[index]) != version:
                raise _stale(what)
            del items[index]
            raw[section] = items

        return await save(collection_id, admin.login, f"without {what} {item_id}", change)


# --- helpers ---------------------------------------------------------------------------------


def _items(raw: Raw, section: Items) -> list[object]:
    """The entries as written; a file edited by hand may contain anything."""
    found: object = raw.get(section, [])
    return cast(list[object], found) if isinstance(found, list) else []


def _id(item: object) -> str | None:
    return str(cast(Raw, item).get("id")) if isinstance(item, dict) and "id" in item else None


def _index(items: Sequence[object], item_id: str) -> int | None:
    return next((i for i, item in enumerate(items) if _id(item) == item_id), None)


def _item_versions(raw: Raw, section: Items) -> dict[str, str]:
    return {
        item_id: _version(item)
        for item in _items(raw, section)
        if (item_id := _id(item)) is not None
    }


def _version(content: object) -> str:
    text = json.dumps(_plain(content), sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _plain(value: object) -> object:
    """Without the differences that rewriting the file makes: ``1`` and ``1.0`` are the same."""
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, Mapping):
        table = cast(Mapping[object, object], value)
        return {str(key): _plain(entry) for key, entry in table.items()}
    if isinstance(value, list | tuple):
        return [_plain(entry) for entry in cast(Sequence[object], value)]
    return value


def _lists_version(raw: Raw) -> str:
    rarities: object = raw.get("rarities", {})
    ordered = list(cast(Raw, rarities).items()) if isinstance(rarities, dict) else rarities
    return _version([ordered, raw.get("weapon_types", []), raw.get("action_types", [])])


def _details_version(raw: Raw) -> str:
    return _version({key: raw.get(key) or "" for key in Details.model_fields})


def _stale(what: str) -> Refused:
    verb = "were" if what.endswith("s") else "was"
    return Refused(
        CollectionSaved(
            outcome="stale", message=f"Not saved: the {what} {verb} changed or deleted meanwhile."
        )
    )


def _refused(field: str, message: str) -> Refused:
    problem = SettingsProblem(path=(field,), message=message)
    return Refused(CollectionSaved(outcome="invalid", message="Not saved:", problems=[problem]))


def _problems(
    error: ValidationError, raw: Raw, section: tuple[Items, str] | None
) -> list[SettingsProblem]:
    found: list[SettingsProblem] = []
    for entry in error.errors():
        message = entry["msg"].removeprefix("Value error, ")
        match entry["loc"]:
            case ("cards" | "packs" as items, int(index), *rest):
                if rest and rest[0] in CARD_KINDS:  # which card model was used
                    rest = rest[1:]
                item_id = _id(_items(raw, items)[index])
                if section == (items, item_id):
                    found.append(SettingsProblem(path=tuple(rest), message=message))
                else:
                    where = ".".join(
                        str(part) for part in (items[:-1], item_id or index + 1, *rest)
                    )
                    found.append(SettingsProblem(path=(), message=f"{where}: {message}"))
            case path:
                found.append(SettingsProblem(path=path, message=message))
    return found
