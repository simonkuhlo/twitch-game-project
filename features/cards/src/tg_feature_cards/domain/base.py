"""What all domain models share."""

from collections.abc import Generator
from contextlib import contextmanager

from pydantic import BaseModel, ConfigDict

ID_PATTERN = r"^[a-z0-9_]+$"
"""Ids are stored in the database, so they are plain lowercase keys that never change."""
QUALIFIED_ID_PATTERN = r"^([a-z0-9_]+/)?[a-z0-9_]+$"
"""An id with the collection it belongs to: ``western/colt``."""


def collection_of(item_id: str) -> str:
    """``western/colt`` → ``western``; empty for an id without a collection."""
    return item_id.rpartition("/")[0]


class StrictModel(BaseModel):
    """Immutable, rejects unknown keys (typos in config), field docstrings as help texts."""

    model_config = ConfigDict(
        frozen=True, extra="forbid", use_attribute_docstrings=True, allow_inf_nan=False
    )


@contextmanager
def known_placeholders() -> Generator[None]:
    """For the validators of configured texts: format each text once with sample values in here,
    so a typo in a ``{placeholder}`` fails at startup, not when the text is needed."""
    try:
        yield
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
