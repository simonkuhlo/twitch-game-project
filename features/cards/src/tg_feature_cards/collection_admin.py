"""What the routes of the Card catalog page share: the collections on disk, the settings that
refer to them, and the players who own their cards."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from fastapi import HTTPException
from pydantic import BaseModel, JsonValue, ValidationError

from tg_contracts import (
    ChannelPointTrigger,
    FeatureSettingsReported,
    FeatureSettingsSaved,
    TriggerSpec,
)
from tg_feature_cards import store
from tg_feature_cards.domain import Collection, collection_of
from tg_feature_cards.library import CollectionLibrary, assemble
from tg_runtime import ConfigError, FeatureStorage, NoReplyError

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings

logger = logging.getLogger(__name__)


class SettingsAccess(Protocol):
    """Reading and saving the feature's own settings (the feature context does both)."""

    async def read_settings(self) -> FeatureSettingsReported: ...

    async def save_settings(
        self, settings: Mapping[str, JsonValue], *, version: str
    ) -> FeatureSettingsSaved: ...


class CollectionUsage(BaseModel):
    """What disabling or removing a collection affects."""

    owned: int
    """Copies of its cards all players own."""
    used_by: list[str]
    """Rewards, commands and settings that name its cards or packs."""
    needed: bool
    """No other enabled collection has a character, so nobody could play without it."""


@dataclass(frozen=True)
class CollectionAdmin:
    library: CollectionLibrary
    settings: CardsSettings
    """``settings``, ``pack_triggers`` and ``running`` are what the system was started with."""
    pack_triggers: Sequence[TriggerSpec]
    running: Mapping[str, Collection]
    storage: FeatureStorage
    access: SettingsAccess

    async def saved_settings(self) -> CardsSettings:
        """As saved in the config now; without a manager, what the system runs with."""
        try:
            reported = await self.access.read_settings()
            return type(self.settings).model_validate(reported.settings)
        except NoReplyError, ValidationError:
            return self.settings

    def existing(self, collection_id: str) -> str:
        if collection_id not in self.library.ids():
            raise HTTPException(404, f"There is no collection {collection_id!r}.")
        return collection_id

    def check(self, settings: CardsSettings, collection_id: str, collection: Collection) -> None:
        """Raises :class:`ConfigError` if ``collection`` doesn't fit the other collections and
        the settings that refer to it."""
        assemble(
            settings,
            self.pack_triggers,
            {**self._others(collection_id), collection_id: collection},
        )

    def _others(self, collection_id: str) -> dict[str, Collection]:
        """Every other collection that is valid (a broken one is its own problem)."""
        found: dict[str, Collection] = {}
        for other in self.library.ids():
            if other != collection_id:
                try:
                    found[other] = self.library.load(other)
                except ConfigError as error:
                    logger.warning("%s", error)
        return found

    async def owned(self, collection_id: str) -> dict[str, int]:
        """Card id without the collection → copies all players own."""
        return {
            card_id.rpartition("/")[2]: count
            for card_id, count in (await self.storage.run(store.owned_totals)).items()
            if collection_of(card_id) == collection_id
        }

    async def usage(self, collection_id: str) -> CollectionUsage:
        settings = await self.saved_settings()
        used_by = [
            f"the reward {trigger.title!r}"
            if isinstance(trigger, ChannelPointTrigger)
            else f"the command !{trigger.command}"
            for trigger in self.pack_triggers
            if collection_of(trigger.args.get("pack", "")) == collection_id
        ]
        if collection_of(settings.default_character or "") == collection_id:
            used_by.append("the default character")
        if any(collection_of(card_id) == collection_id for card_id in settings.starter_cards):
            used_by.append("the starter cards")
        others = self._others(collection_id)
        return CollectionUsage(
            owned=sum((await self.owned(collection_id)).values()),
            used_by=used_by,
            needed=collection_id in settings.collections
            and not any(
                card.kind == "character"
                for other in settings.collections
                if other in others
                for card in others[other].cards
            ),
        )

    async def set_enabled(self, collection_id: str, enabled: bool) -> None:
        """Change the setting ``collections`` through the manager, which checks the whole
        system first. A newly enabled collection goes last."""
        try:
            reported = await self.access.read_settings()
        except NoReplyError:
            raise HTTPException(
                503, "This changes the settings, which needs the manager (tgame run or tgame dev)."
            ) from None
        if reported.settings is None or reported.error is not None:
            raise HTTPException(409, f"The saved settings are invalid: {reported.error}")
        if any(path[:1] == ("collections",) for path in reported.locked):
            raise HTTPException(
                409,
                "The setting collections comes from a local config file or an environment "
                "variable; change it there.",
            )
        now = type(self.settings).model_validate(reported.settings).collections
        if (collection_id in now) == enabled:
            return
        wanted = [i for i in now if i != collection_id] + [collection_id] * enabled
        try:
            saved = await self.access.save_settings(
                {**reported.settings, "collections": list[JsonValue](wanted)},
                version=reported.version,
            )
        except NoReplyError:
            raise HTTPException(503, "The manager didn't answer.") from None
        if saved.outcome not in ("saved", "unchanged"):
            what = "enabled" if enabled else "disabled"
            raise HTTPException(409, f"The collection can't be {what}: {saved.message}")
