"""What the routes of the Card catalog page share: the collections on disk, the settings that
refer to them, and the players who own their cards."""

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import HTTPException
from pydantic import BaseModel, JsonValue, ValidationError

from tg_contracts import TriggerSpec
from tg_feature_cards import store
from tg_feature_cards.domain import Collection, collection_of
from tg_feature_cards.library import CollectionLibrary, assemble
from tg_feature_cards.rewards import OPEN_PACK, check_packs_left, trigger_name
from tg_feature_cards.saving import SettingsAccess, save_changed, settings_to_change
from tg_runtime import ConfigError, FeatureStorage, NoReplyError

if TYPE_CHECKING:  # feature.py imports this module
    from tg_feature_cards.feature import CardsSettings

logger = logging.getLogger(__name__)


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

    async def saved_triggers(self) -> Sequence[TriggerSpec]:
        """Of ``open_pack``, as saved in the config now; without a manager, or while the saved
        config is invalid, what the system runs with."""
        try:
            reported = await self.access.read_settings()
        except NoReplyError:
            return self.pack_triggers
        return self.pack_triggers if reported.error else reported.triggers.get(OPEN_PACK, ())

    def existing(self, collection_id: str) -> str:
        if collection_id not in self.library.ids():
            raise HTTPException(404, f"There is no collection {collection_id!r}.")
        return collection_id

    def check(
        self,
        settings: CardsSettings,
        triggers: Sequence[TriggerSpec],
        collection_id: str,
        collection: Collection,
    ) -> None:
        """Raises :class:`ConfigError` if ``collection`` doesn't fit the other collections and
        the settings and ``open_pack`` triggers that refer to it."""
        if collection_id in settings.collections:
            check_packs_left(triggers, collection_id, collection)
        assemble(
            settings,
            triggers,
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
            trigger_name(trigger)
            for trigger in await self.saved_triggers()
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
        settings, version = await settings_to_change(self.access, ("collections",))
        now = type(self.settings).model_validate(settings).collections
        if (collection_id in now) == enabled:
            return
        wanted = [i for i in now if i != collection_id] + [collection_id] * enabled
        await save_changed(
            self.access,
            {**settings, "collections": list[JsonValue](wanted)},
            version,
            refused=f"The collection can't be {'enabled' if enabled else 'disabled'}",
        )
