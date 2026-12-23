"""The admin API for sharing collections, part of the Card catalog page's API under
``/f/cards/api/admin``:

- ``GET  /collections/{id}/export/check``  what whoever gets the file would miss
- ``GET  /collections/{id}/export``        the collection as one file
- ``POST /import/preview?id=``             the file as body: what is in it, see
  :class:`ImportPreview`; installs nothing
- ``POST /import?id=&expected=&enable=``   the same file again: install it. ``expected`` is the
  preview's ``version``, so nothing is replaced that the admin hasn't seen
- ``POST /collections/{id}/images?name=``  an image as body: store it in the collection

Files are sent as they are, not as a form.
"""

import asyncio
import base64
import logging

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from tg_feature_cards.collections.admin import CollectionAdmin
from tg_feature_cards.collections.sharing import (
    Package,
    RefusedError,
    allowed_image,
    export_warnings,
    image_name,
    megabytes,
    pack,
    unpack,
    used_images,
)
from tg_feature_cards.domain import Collection
from tg_runtime import ConfigError, CurrentAdmin, log_fields

logger = logging.getLogger(__name__)


class ExportCheck(BaseModel):
    warnings: list[str]


class CardChange(BaseModel):
    id: str
    name: str
    owned: int
    """Copies all players own."""


class CollectionChanges(BaseModel):
    """What an import would change in the collection that is there."""

    added: list[CardChange]
    changed: list[CardChange]
    removed: list[CardChange]


class PreviewImage(BaseModel):
    path: str
    url: str
    """The image itself, as a ``data:`` URL."""


class ImportPreview(BaseModel):
    id: str
    """What it would be installed as."""
    name: str
    author: str
    license: str
    description: str
    collection_version: str
    cards: dict[str, int]
    """Kind name → number of cards."""
    packs: list[str]
    image_count: int
    images: list[PreviewImage]
    """The first few."""
    warnings: list[str]
    problems: list[str]
    """Reasons it can't be installed like this."""
    exists: bool
    changes: CollectionChanges | None
    """If it exists (``None`` too if the one there is broken)."""
    version: str
    """Of the collection that is there; empty: none. Send it back as ``expected``."""


class Imported(BaseModel):
    id: str
    enabled: bool
    replaced: str | None
    """Folder where the replaced collection is now."""


class ImageAdded(BaseModel):
    image: str
    """What to write into a card's or pack's ``image``."""
    images: list[str]


def add_sharing_routes(router: APIRouter, admin_: CollectionAdmin) -> None:
    library = admin_.library
    limits = admin_.settings.collection_limits
    kinds = admin_.settings.texts.kinds

    async def body_of(request: Request, limit_mb: float) -> bytes:
        """The body, but never more than the limit in memory."""
        content = bytearray()
        async for chunk in request.stream():
            content += chunk
            if len(content) > megabytes(limit_mb):
                raise HTTPException(413, f"The file is bigger than {limit_mb:g} MB.")
        return bytes(content)

    async def package_of(request: Request) -> Package:
        content = await body_of(request, limits.max_packed_mb)
        try:
            return await asyncio.to_thread(unpack, content, limits)
        except RefusedError as error:
            raise HTTPException(422, str(error)) from None

    def loaded(collection_id: str) -> Collection:
        admin_.existing(collection_id)
        try:
            return library.load(collection_id)
        except ConfigError as error:
            raise HTTPException(409, f"The collection is invalid: {error}") from None

    def contents(collection_id: str, collection: Collection) -> dict[str, bytes | None]:
        return {path: library.read_image(collection_id, path) for path in used_images(collection)}

    def version_of(collection_id: str) -> str:
        return library.version(collection_id) if collection_id in library.ids() else ""

    async def problems_with(package: Package, collection_id: str) -> list[str]:
        """Why it can't be installed under this id, checked with the enabled collections."""
        if collection_id not in library.ids() and library.folder(collection_id).exists():
            return [f"There is a folder {collection_id!r} that isn't a collection."]
        settings = await admin_.saved_settings()
        triggers = await admin_.saved_triggers()
        if collection_id not in settings.collections:
            settings = settings.model_copy(
                update={"collections": (*settings.collections, collection_id)}
            )
        try:
            admin_.check(settings, triggers, collection_id, package.collection)
        except ConfigError as error:
            return [str(error)]
        return []

    async def changes(collection_id: str, new: Collection) -> CollectionChanges | None:
        try:
            old = {card.id: card for card in library.load(collection_id).cards}
        except ConfigError:
            return None
        cards = {card.id: card for card in new.cards}
        owned = await admin_.owned(collection_id)

        def listed(ids: list[str]) -> list[CardChange]:
            return [
                CardChange(id=i, name=(cards.get(i) or old[i]).name, owned=owned.get(i, 0))
                for i in ids
            ]

        return CollectionChanges(
            added=listed([i for i in cards if i not in old]),
            changed=listed([i for i in cards if i in old and cards[i] != old[i]]),
            removed=listed([i for i in old if i not in cards]),
        )

    @router.get("/collections/{collection_id}/export/check")
    async def check_export(collection_id: str) -> ExportCheck:  # pyright: ignore[reportUnusedFunction]
        collection = loaded(collection_id)
        images = await asyncio.to_thread(contents, collection_id, collection)
        return ExportCheck(warnings=export_warnings(collection, images))

    @router.get("/collections/{collection_id}/export")
    async def export(collection_id: str) -> Response:  # pyright: ignore[reportUnusedFunction]
        collection = loaded(collection_id)

        def packed() -> bytes:
            return pack(collection_id, collection, contents(collection_id, collection))

        return Response(
            await asyncio.to_thread(packed),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{collection_id}.zip"'},
        )

    @router.post("/import/preview")
    async def preview(request: Request, id: str = "") -> ImportPreview:  # pyright: ignore[reportUnusedFunction]
        package = await package_of(request)
        collection = package.collection
        target = id or package.id
        try:
            problems = await problems_with(package, target)
        except ConfigError as error:  # not an id
            raise HTTPException(422, str(error)) from None
        exists = target in library.ids()
        kind_names = [kinds.of(card.kind) for card in collection.cards]
        return ImportPreview(
            id=target,
            name=collection.name,
            author=collection.author,
            license=collection.license,
            description=collection.description,
            collection_version=collection.version,
            cards={name: kind_names.count(name) for name in dict.fromkeys(kind_names)},
            packs=[card_pack.name for card_pack in collection.packs],
            image_count=len(package.images),
            images=[
                PreviewImage(path=path, url=_data_url(path, content))
                for path, content in list(package.images.items())[: limits.preview_images]
            ],
            warnings=package.warnings,
            problems=problems,
            exists=exists,
            changes=await changes(target, collection) if exists else None,
            version=version_of(target),
        )

    @router.post("/import", status_code=201)
    async def install(  # pyright: ignore[reportUnusedFunction]
        request: Request, id: str, admin: CurrentAdmin, expected: str = "", enable: bool = True
    ) -> Imported:
        package = await package_of(request)
        try:
            problems = await problems_with(package, id)
            if problems:
                raise HTTPException(422, problems)
            staged = await asyncio.to_thread(library.stage, package.collection, package.images)
        except ConfigError as error:
            raise HTTPException(422, str(error)) from None
        except OSError as error:
            raise HTTPException(409, f"The files can't be written: {error}") from None
        try:
            # No await between this check and the change, so nothing can come in between.
            if version_of(id) != expected:
                raise HTTPException(409, "The collection changed meanwhile. Look at it again.")
            replaced = library.install(id, staged)
        except OSError as error:
            raise HTTPException(409, f"Nothing was changed, a file is in use: {error}") from None
        finally:
            library.discard(staged)  # gone already if it was installed
        if replaced is None and enable:
            try:
                await admin_.set_enabled(id, True)
            except HTTPException:
                library.discard(library.folder(id))  # installed above, nothing else is in it
                raise
        logger.info(
            "Admin %s imported collection %s (%d cards)",
            admin.login,
            id,
            len(package.collection.cards),
            extra=log_fields(admin=admin.login, collection=id),
        )
        return Imported(
            id=id,
            enabled=id in (await admin_.saved_settings()).collections,
            replaced=None if replaced is None else str(replaced.resolve()),
        )

    @router.post("/collections/{collection_id}/images", status_code=201)
    async def add_image(  # pyright: ignore[reportUnusedFunction]
        request: Request, collection_id: str, name: str, admin: CurrentAdmin
    ) -> ImageAdded:
        admin_.existing(collection_id)
        content = await body_of(request, limits.max_file_mb)
        there = library.images(collection_id)
        if len(there) >= limits.max_files:
            raise HTTPException(422, f"The collection already has {limits.max_files} images.")
        if sum(there.values()) + len(content) > megabytes(limits.max_unpacked_mb):
            raise HTTPException(
                422, f"The collection would be bigger than {limits.max_unpacked_mb:g} MB."
            )
        try:
            image = library.add_image(collection_id, image_name(name, content), content)
        except RefusedError as error:
            raise HTTPException(422, str(error)) from None
        except OSError as error:
            raise HTTPException(409, f"The image can't be written: {error}") from None
        logger.info(
            "Admin %s added %s to collection %s",
            admin.login,
            image,
            collection_id,
            extra=log_fields(admin=admin.login, collection=collection_id),
        )
        return ImageAdded(image=image, images=list(library.images(collection_id)))


def _data_url(path: str, content: bytes) -> str:
    kind = "jpeg" if allowed_image(path) == "jpg" else allowed_image(path)
    return f"data:image/{kind};base64,{base64.b64encode(content).decode()}"
