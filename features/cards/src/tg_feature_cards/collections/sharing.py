"""A collection as one file to pass on: packing, and unpacking files that can't be trusted.

The file is a zip with ``export.toml`` (format version and the collection's id),
``collection.toml`` and the images the cards and packs use. Nothing here touches the disk, and
an unpacked file is checked completely before anything of it is used.
"""

import io
import ntpath
import re
import stat
import tomllib
import zipfile
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Literal

import tomlkit
from pydantic import BaseModel, Field

from tg_feature_cards.collections.upgrade import upgrade
from tg_feature_cards.domain import ID_PATTERN, Collection, StrictModel
from tg_feature_cards.domain.cards import images_of
from tg_runtime import ConfigError
from tg_runtime.settings import validate

FORMAT = 3
"""Raise it when older versions of the game can't read the file any more."""
FORMAT_WITHOUT_SPRITES = 2
"""What a collection without any sprite is exported as, so that older versions can read it."""
EXPORT_FILE = "export.toml"
COLLECTION_FILE = "collection.toml"

ImageType = Literal["png", "jpg", "webp"]
IMAGE_SUFFIXES: dict[str, ImageType] = {
    ".png": "png",
    ".jpg": "jpg",
    ".jpeg": "jpg",
    ".webp": "webp",
}
"""Allowed images. SVG is not: it can contain scripts."""
IMAGE_TYPES_TEXT = "PNG, JPG and WebP"


class CollectionLimits(StrictModel):
    """How big collections may be that are imported or get images uploaded."""

    max_packed_mb: float = Field(default=50, gt=0)
    """Size of an imported file."""
    max_unpacked_mb: float = Field(default=200, gt=0)
    """Size of everything in a collection together."""
    max_file_mb: float = Field(default=10, gt=0)
    """Size of one image (or of the ``collection.toml``)."""
    max_files: int = Field(default=1000, ge=1)
    """Files in a collection."""
    max_pack_cards: int = Field(default=100, ge=1)
    """Cards one opening of an imported pack may give; a huge number would stall the game."""
    preview_images: int = Field(default=12, ge=0)
    """Images shown before importing."""


class RefusedError(Exception):
    """The file can't be used; the message says why."""


class ExportInfo(BaseModel):
    """The content of ``export.toml``. Unknown keys are fine: a newer version may add some."""

    format: int
    id: str = Field(pattern=ID_PATTERN, max_length=40)


@dataclass(frozen=True)
class Package:
    """An unpacked, checked file."""

    id: str
    """The collection's id where it was exported."""
    collection: Collection
    images: dict[str, bytes]
    """Path inside the collection's folder → content."""
    warnings: list[str] = field(default_factory=list[str])


def megabytes(size: float) -> int:
    return int(size * 1024 * 1024)


def image_type(content: bytes) -> ImageType | None:
    """What an image really is, by its first bytes."""
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "webp"
    return None


def allowed_image(path: str) -> ImageType | None:
    """The image type the name of a file promises; ``None``: not an allowed one."""
    return IMAGE_SUFFIXES.get(PurePosixPath(path).suffix.lower())


def image_problem(path: str, content: bytes) -> str | None:
    promised = allowed_image(path)
    if promised is None:
        return f"{path}: only {IMAGE_TYPES_TEXT} images are allowed"
    if image_type(content) != promised:
        return f"{path}: the content is not a {promised.upper()} image"
    return None


def used_images(collection: Collection) -> list[str]:
    """Paths of the images cards and packs name, each once."""
    named = [image for card in collection.cards for image in images_of(card)]
    named += [card_pack.image for card_pack in collection.packs if card_pack.image is not None]
    return list(dict.fromkeys(named))


def _format_of(collection: Collection) -> int:
    sprites = {"sprite", "held_image"}
    needed = any(sprites & card.model_fields_set for card in collection.cards)
    return FORMAT if needed else FORMAT_WITHOUT_SPRITES


def collection_toml(collection: Collection) -> str:
    """Only what was set: defaults stay out of the file, tags like ``kind`` stay in."""
    return tomlkit.dumps(collection.model_dump(mode="json", exclude_unset=True, exclude_none=True))


# --- Export --------------------------------------------------------------------------------


def export_warnings(collection: Collection, images: Mapping[str, bytes | None]) -> list[str]:
    """What whoever gets the file would miss. ``images``: content of the used images, ``None``
    for those that aren't there."""
    warnings = [
        f"No {name}: say {what}"
        for name, what in (("author", "who made it"), ("license", "what others may do with it"))
        if not getattr(collection, name)
    ]
    for path, content in images.items():
        if content is None:
            warnings.append(f"{path}: there is no such file, so the image will be missing")
        elif problem := image_problem(path, content):
            warnings.append(f"{problem}, so it is left out")
    return warnings


def pack(collection_id: str, collection: Collection, images: Mapping[str, bytes | None]) -> bytes:
    """The file to pass on. Images an import would refuse are left out."""
    info = {"format": _format_of(collection), "id": collection_id}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(EXPORT_FILE, tomlkit.dumps(info))
        archive.writestr(COLLECTION_FILE, collection_toml(collection))
        for path, content in images.items():
            if content is not None and image_problem(path, content) is None:
                archive.writestr(path, content)
    return buffer.getvalue()


# --- Import --------------------------------------------------------------------------------


def unpack(content: bytes, limits: CollectionLimits) -> Package:
    """Check and unpack a file someone made. Raises :class:`RefusedError`."""
    if len(content) > megabytes(limits.max_packed_mb):
        raise RefusedError(f"The file is bigger than {limits.max_packed_mb:g} MB")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            files = _read(archive, limits)
    except (
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,  # a compression method Python doesn't know
        RuntimeError,  # encrypted
        OSError,
        ValueError,
    ) as error:
        raise RefusedError(f"This is not a readable zip file: {error}") from error

    if EXPORT_FILE not in files or COLLECTION_FILE not in files:
        raise RefusedError(
            f"This is not an exported collection: {EXPORT_FILE} or {COLLECTION_FILE} is missing"
        )
    info = _parse(ExportInfo, files.pop(EXPORT_FILE), EXPORT_FILE)
    if info.format > FORMAT:
        raise RefusedError("The file was exported with a newer version of the game; update first")
    collection = _parse(Collection, files.pop(COLLECTION_FILE), COLLECTION_FILE, upgrade)
    for path, image in files.items():
        if problem := image_problem(path, image):
            raise RefusedError(problem)
    for card_pack in collection.packs:
        if max(card_pack.amounts) > limits.max_pack_cards:
            raise RefusedError(
                f"Pack {card_pack.id!r} gives up to {max(card_pack.amounts)} cards at once; "
                f"allowed are {limits.max_pack_cards}"
            )
    warnings = [f"{path}: the image is missing" for path in used_images(collection)]
    warnings = [w for w in warnings if w.rpartition(": ")[0] not in files]
    return Package(info.id, collection, files, warnings)


def _read(archive: zipfile.ZipFile, limits: CollectionLimits) -> dict[str, bytes]:
    """Every file, names and sizes checked. Sizes in a zip can lie, so what counts is what
    comes out, and reading stops at the limit."""
    entries = [entry for entry in archive.infolist() if not entry.is_dir()]
    if len(entries) > limits.max_files + 2:  # and the two .toml files
        raise RefusedError(f"The file contains more than {limits.max_files} files")
    files: dict[str, bytes] = {}
    names: set[str] = set()
    left = megabytes(limits.max_unpacked_mb)
    for entry in entries:
        name = _checked_name(entry)
        if name.lower() in names:  # the same file on Windows
            raise RefusedError(f"{name!r} is in the file twice")
        names.add(name.lower())
        most = min(megabytes(limits.max_file_mb), left)
        with archive.open(entry) as file:
            data = file.read(most + 1)
        if len(data) > most:
            if most == left:
                raise RefusedError(f"Unpacked, it is bigger than {limits.max_unpacked_mb:g} MB")
            raise RefusedError(f"{name}: bigger than {limits.max_file_mb:g} MB")
        left -= len(data)
        files[name] = data
    return files


def _checked_name(entry: zipfile.ZipInfo) -> str:
    name = entry.orig_filename  # `filename` is already cleaned up, differently per system
    parts = name.split("/")
    if (
        "\\" in name
        or ":" in name  # a drive (C:/x.png), which isreserved doesn't mind
        or any(part in ("", ".", "..") for part in parts)
        or ntpath.isreserved(name)  # con.png, names ending in a dot, control characters
    ):
        raise RefusedError(f"{name!r} is not an allowed file name")
    if stat.S_ISLNK(entry.external_attr >> 16):
        raise RefusedError(f"{name} is a link")
    if name not in (EXPORT_FILE, COLLECTION_FILE) and allowed_image(name) is None:
        raise RefusedError(f"{name}: only {IMAGE_TYPES_TEXT} images are allowed")
    return name


def _parse[M: BaseModel](
    model: type[M],
    content: bytes,
    name: str,
    convert: Callable[[dict[str, Any]], dict[str, Any]] = dict,
) -> M:
    try:
        return validate(model, convert(tomllib.loads(content.decode("utf-8"))), source=name)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError) as error:
        raise RefusedError(f"{name} is not valid TOML: {error}") from error
    except ConfigError as error:
        raise RefusedError(str(error)) from error


# --- Uploads -------------------------------------------------------------------------------


def image_name(wanted: str, content: bytes) -> str:
    """A safe file name for an uploaded image, with the ending of what it really is."""
    kind = image_type(content)
    if kind is None:
        raise RefusedError(f"Only {IMAGE_TYPES_TEXT} images are allowed")
    stem = re.sub(r"[^a-z0-9_-]+", "_", PurePosixPath(wanted).stem.lower()).strip("_")[:60]
    if not stem or ntpath.isreserved(stem):
        stem = f"image_{stem}".rstrip("_")
    return f"{stem}.{kind}"
