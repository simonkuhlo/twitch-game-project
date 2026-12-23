"""The admin API of the Card catalog page: collections, served under
``/f/cards/api/admin/collections``. It works on the files, so it is there even when no
collection is enabled yet. Changes apply when the system restarts.

- ``GET  /collections``        every collection there is, see :class:`CollectionList`
- ``POST /collections``        ``{"id": ..., "name": ...}``: create one and enable it (the
  manager writes the setting); ``409`` if it exists
- ``GET  /collections/{id}``   one collection to edit, see :class:`CollectionEdit`
- ``PUT  /collections/{id}``   ``{"collection": {...}, "version": v}``: save the whole
  collection; the answer says what's wrong if it is refused
- ``PUT  /collections/{id}/enabled``  ``{"enabled": bool}``: through the manager
- ``DELETE /collections/{id}``  disable it and move its folder to the removed ones

Exports, imports and images: ``sharing_api.py``.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, JsonValue, ValidationError

from tg_contracts import SettingsProblem, TriggerSpec
from tg_feature_cards.collection_admin import CollectionAdmin, CollectionUsage
from tg_feature_cards.domain import CARD_KINDS, COLLECTIONS_FOLDER, ID_PATTERN, Collection
from tg_feature_cards.library import CollectionLibrary
from tg_feature_cards.rewards_api import add_reward_routes
from tg_feature_cards.saving import SettingsAccess
from tg_feature_cards.sharing import IMAGE_SUFFIXES
from tg_feature_cards.sharing_api import add_sharing_routes
from tg_runtime import ConfigError, CurrentAdmin, FeatureStorage, log_fields

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings

logger = logging.getLogger(__name__)


class CollectionInfo(BaseModel):
    id: str
    name: str
    author: str
    license: str
    version: str
    """The collection's own version text."""
    enabled: bool
    """As saved; ``restart_needed`` tells whether the system runs with it."""
    cards: int
    packs: int
    restart_needed: bool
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
    usage: CollectionUsage
    json_schema: dict[str, JsonValue]
    """Of everything but the cards, which have their own editor."""
    kind_names: dict[str, str]
    owned: dict[str, int]
    """Card id (without the collection) → copies all players own."""
    assets: str
    """URL that images are relative to."""
    images: list[str]
    """Paths of the images in the folder."""
    image_types: list[str]
    """File name endings an upload may have."""
    folder: str
    """Where the collection is on the computer the game runs on."""
    restart_needed: bool
    """The file, or whether it is enabled, differs from what the running system uses."""


class CollectionSave(BaseModel):
    collection: dict[str, JsonValue]
    version: str


class CollectionEnabled(BaseModel):
    enabled: bool


class CollectionRemoved(BaseModel):
    folder: str
    """Where the collection is now."""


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
    admin_ = CollectionAdmin(library, settings, pack_triggers, running, storage, access)
    add_sharing_routes(router, admin_)
    add_reward_routes(router, admin_)

    def loaded(collection_id: str) -> tuple[Collection | None, str | None]:
        """The collection, or why its file can't be used."""
        try:
            return library.load(collection_id), None
        except ConfigError as problem:
            return None, str(problem)

    def restart_needed(collection_id: str, collection: Collection | None, enabled: bool) -> bool:
        return (collection if enabled else None) != running.get(collection_id)

    @router.get("/collections")
    async def collections() -> CollectionList:  # pyright: ignore[reportUnusedFunction]
        enabled = (await admin_.saved_settings()).collections
        found: list[CollectionInfo] = []
        for i in library.ids():
            content, error = loaded(i)
            found.append(
                CollectionInfo(
                    id=i,
                    name=i if content is None else content.name,
                    author="" if content is None else content.author,
                    license="" if content is None else content.license,
                    version="" if content is None else content.version,
                    enabled=i in enabled,
                    cards=0 if content is None else len(content.cards),
                    packs=0 if content is None else len(content.packs),
                    restart_needed=restart_needed(i, content, i in enabled),
                    error=error,
                )
            )
        return CollectionList(collections=found, set_up=set_up)

    @router.post("/collections", status_code=201)
    async def create(body: NewCollectionRequest, admin: CurrentAdmin) -> CollectionEnabled:  # pyright: ignore[reportUnusedFunction]
        if library.folder(body.id).exists():
            raise HTTPException(409, f"There already is a collection {body.id!r}.")
        start = settings.new_collection.model_dump(mode="json")
        library.save(body.id, Collection.model_validate({"name": body.name, **start}))
        try:
            await admin_.set_enabled(body.id, True)
        except HTTPException:
            library.discard(library.folder(body.id))  # created above, nothing else is in it
            raise
        logger.info(
            "Admin %s created collection %s",
            admin.login,
            body.id,
            extra=log_fields(admin=admin.login, collection=body.id),
        )
        return CollectionEnabled(enabled=True)

    @router.get("/collections/{collection_id}")
    async def collection(collection_id: str) -> CollectionEdit:  # pyright: ignore[reportUnusedFunction]
        admin_.existing(collection_id)
        try:
            raw = library.raw(collection_id)
        except ConfigError as problem:
            raise HTTPException(409, f"Fix the file by hand first. {problem}") from None
        content, error = loaded(collection_id)
        enabled = collection_id in (await admin_.saved_settings()).collections
        return CollectionEdit(
            id=collection_id,
            collection=raw,
            version=library.version(collection_id),
            error=error,
            enabled=enabled,
            usage=await admin_.usage(collection_id),
            json_schema=_schema_without_cards(),
            kind_names={kind: settings.texts.kinds.of(kind) for kind in CARD_KINDS},
            owned=await admin_.owned(collection_id),
            assets=f"/f/cards/assets/{COLLECTIONS_FOLDER}/{collection_id}/",
            images=list(library.images(collection_id)),
            image_types=list(IMAGE_SUFFIXES),
            folder=str(library.folder(collection_id).resolve()),
            restart_needed=restart_needed(collection_id, content, enabled),
        )

    @router.put("/collections/{collection_id}")
    async def save(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: CollectionSave, admin: CurrentAdmin
    ) -> CollectionSaved:
        admin_.existing(collection_id)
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
        current = await admin_.saved_settings()
        triggers = await admin_.saved_triggers()
        try:  # together with the other collections and the settings that refer to it
            admin_.check(current, triggers, collection_id, edited)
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

    @router.put("/collections/{collection_id}/enabled")
    async def enable(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: CollectionEnabled, admin: CurrentAdmin
    ) -> CollectionEnabled:
        admin_.existing(collection_id)
        await admin_.set_enabled(collection_id, body.enabled)
        logger.info(
            "Admin %s %s collection %s",
            admin.login,
            "enabled" if body.enabled else "disabled",
            collection_id,
            extra=log_fields(admin=admin.login, collection=collection_id),
        )
        return body

    @router.delete("/collections/{collection_id}")
    async def remove(collection_id: str, admin: CurrentAdmin) -> CollectionRemoved:  # pyright: ignore[reportUnusedFunction]
        admin_.existing(collection_id)
        if collection_id in (await admin_.saved_settings()).collections:
            await admin_.set_enabled(collection_id, False)
        try:
            folder = library.remove(collection_id)
        except OSError as error:
            raise HTTPException(
                409, f"The collection is disabled, but its folder is in use: {error}"
            ) from None
        logger.info(
            "Admin %s removed collection %s, it is in %s now",
            admin.login,
            collection_id,
            folder,
            extra=log_fields(admin=admin.login, collection=collection_id),
        )
        return CollectionRemoved(folder=str(folder.resolve()))

    return router


def _schema_without_cards() -> dict[str, Any]:
    schema = Collection.model_json_schema()
    del schema["properties"]["cards"]
    return schema
