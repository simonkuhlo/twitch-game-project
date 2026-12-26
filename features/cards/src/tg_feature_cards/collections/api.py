"""The admin API of the Card catalog page: collections, served under
``/f/cards/api/admin/collections``. It works on the files, so it is there even when no
collection is enabled yet. Changes apply when the system restarts.

- ``GET  /collections``        every collection there is, see :class:`CollectionList`
- ``POST /collections``        ``{"id": ..., "name": ...}``: create one and enable it (the
  manager writes the setting); ``409`` if it exists
- ``GET  /collections/{id}``   one collection to edit, see :class:`CollectionEdit`
- ``PUT  /collections/{id}/enabled``  ``{"enabled": bool}``: through the manager
- ``DELETE /collections/{id}``  disable it and move its folder to the removed ones

Saving a card, a pack, the rarities and types or the details: ``editing.py``. Rewards:
``rewards_api.py``. Exports, imports and images: ``sharing_api.py``.
"""

import logging
from collections.abc import Mapping, Sequence

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, JsonValue

from tg_contracts import TriggerSpec
from tg_feature_cards.chat import ConditionTexts
from tg_feature_cards.collections.admin import CollectionAdmin, CollectionUsage
from tg_feature_cards.collections.editing import PartVersions, add_editing_routes, part_versions
from tg_feature_cards.collections.library import CollectionLibrary
from tg_feature_cards.collections.rewards_api import add_reward_routes
from tg_feature_cards.collections.sharing import IMAGE_SUFFIXES
from tg_feature_cards.collections.sharing_api import add_sharing_routes
from tg_feature_cards.domain import (
    CARD_KINDS,
    COLLECTIONS_FOLDER,
    ID_PATTERN,
    Collection,
    is_playable,
)
from tg_feature_cards.domain.rules import (
    BLOCKABLE_TRIGGERS,
    OF_ANY_ACTION,
    OWN_ATTACK_TRIGGERS,
    PREFERENCES,
    STATS,
    TARGETS,
    TRIGGERS,
    Preference,
    Stat,
    Target,
    Trigger,
)
from tg_feature_cards.saving import SettingsAccess
from tg_feature_cards.settings import CardsSettings
from tg_runtime import ConfigError, CurrentAdmin, FeatureStorage, log_fields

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
    characters: int
    """How many of the cards are characters that players can play."""
    packs: int
    restart_needed: bool
    error: str | None
    """Why the file can't be used, if it can't."""


class CollectionList(BaseModel):
    collections: list[CollectionInfo]
    set_up: bool
    """Whether the running system has cards to play with."""
    ready: bool
    """Whether it also has a pack, so the guided setup has nothing left that must be done."""


class NewCollectionRequest(BaseModel):
    id: str = Field(pattern=ID_PATTERN, max_length=40)
    name: str = Field(min_length=1, max_length=60)


class RuleOptions(BaseModel):
    """What the rules and effects of cards can say."""

    triggers: list[Trigger] = list(TRIGGERS)
    stats: list[Stat] = list(STATS)
    targets: list[Target] = list(TARGETS)
    preferences: list[Preference] = list(PREFERENCES)
    of_any_action: list[Stat] = [s for s in STATS if s in OF_ANY_ACTION]
    """Those that count for every action card, not only for weapons."""
    own_attacks: list[Trigger] = [t for t in TRIGGERS if t in OWN_ATTACK_TRIGGERS]
    """Those about the owner's own attacks."""
    blockable: list[Trigger] = [t for t in TRIGGERS if t in BLOCKABLE_TRIGGERS]
    """Those a ``block`` effect works with."""


class CollectionEdit(BaseModel):
    id: str
    collection: dict[str, JsonValue]
    """As in the file."""
    versions: PartVersions
    """To save a part, see ``editing.py``."""
    error: str | None
    enabled: bool
    usage: CollectionUsage
    kind_names: dict[str, str]
    restriction_names: dict[str, str]
    """What is written on trophies and unobtainable cards."""
    condition_texts: ConditionTexts
    """How the card face shows when an action card can be used."""
    default_images: dict[str, str]
    """Card kind → URL of the image of cards without one."""
    rule_options: RuleOptions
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


class CollectionEnabled(BaseModel):
    enabled: bool


class CollectionRemoved(BaseModel):
    folder: str
    """Where the collection is now."""


def collections_router(
    library: CollectionLibrary,
    settings: CardsSettings,
    pack_triggers: Sequence[TriggerSpec],
    running: Mapping[str, Collection],
    storage: FeatureStorage,
    access: SettingsAccess,
    *,
    set_up: bool,
    ready: bool,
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
                    characters=0
                    if content is None
                    else sum(is_playable(card, content.rarities) for card in content.cards),
                    packs=0 if content is None else len(content.packs),
                    restart_needed=restart_needed(i, content, i in enabled),
                    error=error,
                )
            )
        return CollectionList(collections=found, set_up=set_up, ready=ready)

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
            versions=part_versions(raw),
            error=error,
            enabled=enabled,
            usage=await admin_.usage(collection_id),
            kind_names={kind: settings.texts.kinds.of(kind) for kind in CARD_KINDS},
            restriction_names={
                "trophy": settings.texts.restrictions.trophy,
                "unobtainable": settings.texts.restrictions.unobtainable,
            },
            condition_texts=settings.texts.conditions,
            default_images={
                kind: f"/f/cards/assets/{settings.images.of(kind)}" for kind in CARD_KINDS
            },
            rule_options=RuleOptions(),
            owned=await admin_.owned(collection_id),
            assets=f"/f/cards/assets/{COLLECTIONS_FOLDER}/{collection_id}/",
            images=list(library.images(collection_id)),
            image_types=list(IMAGE_SUFFIXES),
            folder=str(library.folder(collection_id).resolve()),
            restart_needed=restart_needed(collection_id, content, enabled),
        )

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

    add_editing_routes(router, admin_)
    return router
