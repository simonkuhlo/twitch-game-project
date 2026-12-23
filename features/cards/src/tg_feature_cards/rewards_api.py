"""The routes of the Card catalog page's *Rewards* tab: one channel point reward per pack.

Rewards are ``open_pack`` triggers in the feature's config file, not part of the collection, so
they are saved on their own, through the manager."""

import logging
from collections.abc import Sequence
from typing import TYPE_CHECKING, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tg_contracts import REWARD_PROMPT_LIMIT, REWARD_TITLE_LIMIT, SettingsProblem, TriggerSpec
from tg_feature_cards.rewards import (
    OPEN_PACK,
    PackReward,
    other_triggers,
    reward_of,
    same_titles,
    suggested,
    with_rewards,
)
from tg_feature_cards.saving import valid_settings
from tg_runtime import ConfigError, CurrentAdmin, NoReplyError, log_fields

if TYPE_CHECKING:  # collection_admin.py imports rewards.py, collections_api.py both
    from tg_feature_cards.collection_admin import CollectionAdmin

logger = logging.getLogger(__name__)


class PackRewardInfo(BaseModel):
    id: str
    """With the collection: ``western/starter``."""
    name: str
    reward: PackReward | None
    suggested: PackReward
    """What to start with when the pack gets a reward."""
    others: list[str]
    """What else opens the pack: chat commands and further rewards."""


class CollectionRewards(BaseModel):
    packs: list[PackRewardInfo]
    version: str
    locked: bool
    """Set in a local config file or an environment variable, so not changeable here."""
    restart_needed: bool
    """The saved triggers differ from what the running system uses."""
    title_limit: int = REWARD_TITLE_LIMIT
    prompt_limit: int = REWARD_PROMPT_LIMIT
    """Characters a reward's title and description may have."""


class RewardsSave(BaseModel):
    rewards: dict[str, PackReward | None]
    """By pack id, only the changed ones; ``None``: no reward."""
    version: str


class RewardsSaved(BaseModel):
    outcome: Literal["saved", "invalid", "stale"]
    message: str = ""
    problems: list[SettingsProblem] = []
    """Paths are the pack's id and the field."""


def add_reward_routes(router: APIRouter, admin_: CollectionAdmin) -> None:
    def pack_names(collection_id: str) -> dict[str, str]:
        """Pack id → name, of the collection as saved."""
        admin_.existing(collection_id)
        try:
            content = admin_.library.load(collection_id)
        except ConfigError as problem:
            raise HTTPException(409, f"Fix the collection first. {problem}") from None
        return {f"{collection_id}/{pack.id}": pack.name for pack in content.packs}

    @router.get("/collections/{collection_id}/rewards")
    async def rewards(collection_id: str) -> CollectionRewards:  # pyright: ignore[reportUnusedFunction]
        names = pack_names(collection_id)
        reported = await valid_settings(admin_.access)
        triggers = reported.triggers.get(OPEN_PACK, ())
        new = admin_.settings.new_reward
        return CollectionRewards(
            packs=[
                PackRewardInfo(
                    id=pack_id,
                    name=name,
                    reward=reward_of(triggers, pack_id),
                    suggested=suggested(new, name),
                    others=other_triggers(triggers, pack_id),
                )
                for pack_id, name in names.items()
            ],
            version=reported.version,
            locked=OPEN_PACK in reported.locked_triggers,
            restart_needed=list(triggers) != list(admin_.pack_triggers),
        )

    @router.put("/collections/{collection_id}/rewards")
    async def save(  # pyright: ignore[reportUnusedFunction]
        collection_id: str, body: RewardsSave, admin: CurrentAdmin
    ) -> RewardsSaved:
        names = pack_names(collection_id)
        if unknown := [pack_id for pack_id in body.rewards if pack_id not in names]:
            raise HTTPException(404, f"The collection has no pack {', '.join(unknown)}.")
        reported = await valid_settings(admin_.access)
        if OPEN_PACK in reported.locked_triggers:
            raise HTTPException(
                409,
                "The rewards come from a local config file or an environment variable; change "
                "them there.",
            )
        if reported.version != body.version:
            return _stale()
        triggers, problems = with_rewards(reported.triggers.get(OPEN_PACK, ()), body.rewards)
        everything: list[TriggerSpec] = [*triggers]
        for action, others in reported.triggers.items():
            everything += others if action != OPEN_PACK else ()
        problems += same_titles(body.rewards, everything)
        if problems:
            return RewardsSaved(
                outcome="invalid", message="Not saved: some values are invalid.", problems=problems
            )
        return await _save(triggers, body.version, collection_id, admin.login)

    async def _save(
        triggers: Sequence[TriggerSpec], version: str, collection_id: str, login: str
    ) -> RewardsSaved:
        try:
            saved = await admin_.access.save_triggers(OPEN_PACK, triggers, version=version)
        except NoReplyError:
            raise HTTPException(503, "The manager didn't answer.") from None
        if saved.outcome == "stale":
            return _stale()
        if saved.outcome == "invalid":
            return RewardsSaved(outcome="invalid", message=f"Not saved: {saved.message}")
        logger.info(
            "Admin %s changed the pack rewards of collection %s",
            login,
            collection_id,
            extra=log_fields(admin=login, collection=collection_id),
        )
        return RewardsSaved(outcome="saved")


def _stale() -> RewardsSaved:
    return RewardsSaved(
        outcome="stale", message="The configuration changed meanwhile. Load the rewards again."
    )
