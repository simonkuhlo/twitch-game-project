"""Changing the feature's own settings and triggers from the admin area. The manager
owns the config files: it checks the whole system before it writes, and the change applies after
a restart."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from fastapi import HTTPException
from pydantic import JsonValue

from tg_contracts import FeatureSettingsReported, FeatureSettingsSaved, TriggerSpec
from tg_runtime import NoReplyError


class SettingsAccess(Protocol):
    """Reading and saving the feature's own settings and triggers (the feature context does
    both)."""

    async def read_settings(self) -> FeatureSettingsReported: ...

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved: ...

    async def save_triggers(
        self, action: str, triggers: Sequence[TriggerSpec], *, version: str
    ) -> FeatureSettingsSaved: ...


async def valid_settings(access: SettingsAccess) -> FeatureSettingsReported:
    """The feature's configuration as saved. Raises an ``HTTPException`` that says why if it
    can't be edited."""
    try:
        reported = await access.read_settings()
    except NoReplyError:
        raise HTTPException(
            503, "This changes the settings, which needs the manager (tgame run or tgame dev)."
        ) from None
    if reported.settings is None or reported.error is not None:
        raise HTTPException(409, f"The saved settings are invalid: {reported.error}")
    return reported


async def settings_to_change(
    access: SettingsAccess, path: tuple[str, ...]
) -> tuple[dict[str, JsonValue], str]:
    """The saved settings and their version, to change what is at ``path``. Raises an
    ``HTTPException`` that says why if that isn't possible."""
    reported = await valid_settings(access)
    # Locked can be the setting itself, something in it, or a table around it.
    if any(all(a == b for a, b in zip(locked, path, strict=False)) for locked in reported.locked):
        raise HTTPException(
            409,
            f"The setting {'.'.join(path)} comes from a local config file or an environment "
            "variable; change it there.",
        )
    return reported.settings or {}, reported.version


async def save_changed(
    access: SettingsAccess, settings: Mapping[str, JsonValue], version: str, *, refused: str
) -> None:
    """Save what :func:`settings_to_change` gave, changed. ``refused`` starts the message if
    the manager doesn't accept it."""
    try:
        saved = await access.save_settings(settings, version=version)
    except NoReplyError:
        raise HTTPException(503, "The manager didn't answer.") from None
    if saved.outcome not in ("saved", "unchanged"):
        raise HTTPException(409, f"{refused}: {saved.message}")
