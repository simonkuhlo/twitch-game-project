"""The admin API of the Card catalog page: collections, served under
``/f/cards/api/admin/collections``. It works on the files, so it is there even when no
collection is enabled yet. Changes apply when the system restarts.

- ``GET  /collections``        every collection there is, see :class:`CollectionList`
- ``POST /collections``        ``{"id": ..., "name": ...}``: create one and enable it (the
  manager writes the setting); ``409`` if it exists
- ``GET  /collections/{id}``   one collection to edit, see :class:`CollectionEdit`
- ``PUT  /collections/{id}``   ``{"collection": {...}, "version": v}``: save the whole
  collection; the answer says what's wrong if it is refused
"""

import logging
import shutil
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, Protocol

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, JsonValue, ValidationError

from tg_contracts import (
    FeatureSettingsReported,
    FeatureSettingsSaved,
    SettingsProblem,
    TriggerSpec,
)
from tg_feature_cards import store
from tg_feature_cards.domain import (
    CARD_KINDS,
    COLLECTIONS_FOLDER,
    ID_PATTERN,
    Collection,
    collection_of,
)
from tg_feature_cards.library import CollectionLibrary, assemble
from tg_runtime import ConfigError, CurrentAdmin, FeatureStorage, NoReplyError, log_fields

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings

logger = logging.getLogger(__name__)


class SettingsAccess(Protocol):
    """Reading and saving the feature's own settings (the feature context does both)."""

    async def read_settings(self) -> FeatureSettingsReported: ...

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved: ...


class CollectionInfo(BaseModel):
    id: str
    name: str
    enabled: bool
    cards: int
    packs: int
    error: str | None
    """Why the file can't be used, if it can't."""


class CollectionList(BaseModel):
    collections: list[CollectionInfo]
    set_up: bool
    """Whether the running system has cards to play with."""


class NewCollectionRequest(BaseModel):
    id: str = Field(pattern=ID_PATTERN, max_length=40)
    name: str = Field(min_length=1, max_length=60)


class CollectionEdit(BaseModel):
    id: str
    collection: dict[str, JsonValue]
    """As in the file."""
    version: str
    error: str | None
    enabled: bool
    json_schema: dict[str, JsonValue]
    """Of everything but the cards, which have their own editor."""
    kind_names: dict[str, str]
    owned: dict[str, int]
    """Card id (without the collection) → copies all players own."""
    assets: str
    """URL that images are relative to."""
    folder: str
    """Where the collection is on the computer the game runs on."""
    restart_needed: bool
    """The file differs from what the running system uses."""


class CollectionSave(BaseModel):
    collection: dict[str, JsonValue]
    version: str


class CollectionSaved(BaseModel):
    outcome: Literal["saved", "invalid", "stale"]
    message: str = ""
    problems: list[SettingsProblem] = []


def collections_router(
    library: CollectionLibrary,
    settings: CardsSettings,
    pack_triggers: Sequence[TriggerSpec],
    running: Mapping[str, Collection],
    storage: FeatureStorage,
    access: SettingsAccess,
    *,
    set_up: bool,
) -> APIRouter:
    """``settings``, ``pack_triggers`` and ``running`` are what the system was started with."""
    router = APIRouter()

    async def saved_settings() -> CardsSettings:
        """As saved in the config now; without a manager, what the system runs with."""
        try:
            reported = await access.read_settings()
            return type(settings).model_validate(reported.settings)
        except NoReplyError, ValidationError:
            return settings

    def existing(collection_id: str) -> str:
        if collection_id not in library.ids():
            raise HTTPException(404, f"There is no collection {collection_id!r}.")
        return collection_id

    def others(collection_id: str) -> dict[str, Collection]:
        """Every other collection that is valid (a broken one is its own problem)."""
        found: dict[str, Collection] = {}
        for other in library.ids():
            if other != collection_id:
                try:
                    found[other] = library.load(other)
                except ConfigError as error:
                    logger.warning("%s", error)
        return found

    @router.get("/collections")
    async def collections() -> CollectionList:  # pyright: ignore[reportUnusedFunction]
        enabled = (await saved_settings()).collections
        found: list[CollectionInfo] = []
        for i in library.ids():
            try:
                loaded, error = library.load(i), None
            except ConfigError as problem:
                loaded, error = None, str(problem)
            found.append(
                CollectionInfo(
                    id=i,
                    name=i if loaded is None else loaded.name,
                    enabled=i in enabled,
                    cards=0 if loaded is None else len(loaded.cards),
                    packs=0 if loaded is None else len(loaded.packs),
                    error=error,
                )
            )
        return CollectionList(collections=found, set_up=set_up)

    @router.post("/collections", status_code=201)
    async def create(body: NewCollectionRequest, admin: CurrentAdmin) -> CollectionInfo:  # pyright: ignore[reportUnusedFunction]
        if library.folder(body.id).exists():
            raise HTTPException(409, f"There already is a collection {body.id!r}.")
        try:
            reported = await access.read_settings()
        except NoReplyError:
            raise HTTPException(
                503, "Creating a collection needs the manager (tgame run or tgame dev)."
            ) from None
        if reported.settings is None or reported.error is not None:
            raise HTTPException(409, f"The saved settings are invalid: {reported.error}")
        start = settings.new_collection.model_dump(mode="json")
        library.save(body.id, Collection.model_validate({"name": body.name, **start}))
        enabled = [*type(settings).model_validate(reported.settings).collections, body.id]
        try:
            saved = await access.save_settings(
                {**reported.settings, "collections": list[JsonValue](enabled)},
                version=reported.version,
            )
            refused = None if saved.outcome in ("saved", "unchanged") else saved.message
        except NoReplyError:
            refused = "The manager didn't answer."
        if refused is not None:
            shutil.rmtree(library.folder(body.id))  # created above, nothing else is in it
            raise HTTPException(409, f"The collection can't be enabled: {refused}")
        logger.info(
            "Admin %s created collection %s",
            admin.login,
            body.id,
            extra=log_fields(admin=admin.login, collection=body.id),
        )
        return CollectionInfo(
            id=body.id, name=body.name, enabled=True, cards=0, packs=0, error=None
        )

    @router.get("/collections/{collection_id}")
    async def collection(collection_id: str) -> CollectionEdit:  # pyright: ignore[reportUnusedFunction]
        existing(collection_id)
        try:
            raw = library.raw(collection_id)
        except ConfigError as problem:
            raise HTTPException(409, f"Fix the file by hand first. {problem}") from None
        try:
            loaded, error = library.load(collection_id), None
        except ConfigError as problem:
            loaded, error = None, str(problem)
        enabled = collection_id in (await saved_settings()).collections
        owned = await storage.run(store.owned_totals)
        return CollectionEdit(
            id=collection_id,
            collection=raw,
            version=library.version(collection_id),
            error=error,
            enabled=enabled,
            json_schema=_schema_without_cards(),
            kind_names={kind: settings.texts.kinds.of(kind) for kind in CARD_KINDS},
            owned={
                card_id.rpartition("/")[2]: count
                for card_id, count in owned.items()
                if collection_of(card_id) == collection_id
            },
            assets=f"/f/cards/assets/{COLLECTIONS_FOLDER}/{collection_id}/",
            folder=str(library.folder(collection_id).resolve()),
            restart_needed=enabled and loaded != running.get(collection_id),
        )

    @router.put("/collections/{collection_id}")
    async def save(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: CollectionSave, admin: CurrentAdmin
    ) -> CollectionSaved:
        existing(collection_id)
        try:
            edited = Collection.model_validate(body.collection)
        except ValidationError as error:
            problems = [
                SettingsProblem(path=tuple(e["loc"]), message=e["msg"]) for e in error.errors()
            ]
            return CollectionSaved(
                outcome="invalid",
                message="Not saved: some values are invalid.",
                problems=problems,
            )
        current = await saved_settings()
        try:  # together with the other collections and the settings that refer to it
            assemble(current, pack_triggers, {**others(collection_id), collection_id: edited})
        except ConfigError as error:
            return CollectionSaved(outcome="invalid", message=f"Not saved: {error}")
        # No await between this check and the write, so no other save can come in between.
        if library.version(collection_id) != body.version:
            return CollectionSaved(
                outcome="stale", message="The collection changed meanwhile. Load it again."
            )
        library.save(collection_id, edited)
        logger.info(
            "Admin %s saved collection %s (%d cards)",
            admin.login,
            collection_id,
            len(edited.cards),
            extra=log_fields(admin=admin.login, collection=collection_id),
        )
        return CollectionSaved(outcome="saved")

    return router


def _schema_without_cards() -> dict[str, Any]:
    schema = Collection.model_json_schema()
    del schema["properties"]["cards"]
    return schema
