"""What all domain models share."""

from pydantic import BaseModel, ConfigDict

ID_PATTERN = r"^[a-z0-9_]+$"
"""Ids are stored in the database, so they are plain lowercase keys that never change."""


class StrictModel(BaseModel):
    """Immutable, rejects unknown keys (typos in config), field docstrings as help texts."""

    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)
