"""Which packs viewers can open: the triggers of the ``open_pack`` action, seen per pack.

A trigger names its pack in ``args.pack``. The *Rewards* tab of the Card catalog page edits one
channel point reward per pack; everything else that opens a pack (chat commands, further
rewards) is only shown there and edited in the manager.
"""

from collections.abc import Mapping, Sequence
from typing import Self

from pydantic import BaseModel, Field, ValidationError, model_validator

from tg_contracts import (
    REWARD_PROMPT_LIMIT,
    REWARD_TITLE_LIMIT,
    ChannelPointTrigger,
    SettingsProblem,
    TriggerSpec,
)
from tg_feature_cards.domain import Collection, StrictModel, collection_of
from tg_runtime import ConfigError

OPEN_PACK = "open_pack"
"""The action that opens a pack."""


class NewReward(StrictModel):
    """What the *Card catalog* page suggests when a pack gets a channel point reward."""

    title: str = Field(default="Open {pack}", min_length=1)
    """``{pack}`` is the pack's name. Cut to the 45 characters Twitch allows."""
    cost: int = Field(default=300, ge=1)
    """Channel points."""
    prompt: str = Field(default="", max_length=REWARD_PROMPT_LIMIT)
    """Description shown with the reward; ``{pack}`` works here too."""

    @model_validator(mode="after")
    def _placeholders_are_known(self) -> Self:
        try:
            self.title.format(pack="p")
            self.prompt.format(pack="p")
        except (KeyError, IndexError, ValueError) as error:
            raise ValueError(f"unknown or broken placeholder in a text: {error}") from error
        return self


class PackReward(BaseModel):
    """The part of a :class:`ChannelPointTrigger` the page edits. Its limits are checked when
    it becomes a trigger, so they are defined in one place."""

    title: str
    cost: int
    prompt: str = ""
    cooldown_seconds: int | None = None
    background_color: str | None = None


def suggested(new: NewReward, pack_name: str) -> PackReward:
    return PackReward(
        title=new.title.format(pack=pack_name)[:REWARD_TITLE_LIMIT].strip(),
        cost=new.cost,
        prompt=new.prompt.format(pack=pack_name)[:REWARD_PROMPT_LIMIT],
    )


def trigger_name(trigger: TriggerSpec) -> str:
    if isinstance(trigger, ChannelPointTrigger):
        return f"the reward {trigger.title!r}"
    return f"the command !{trigger.command}"


def pack_of(trigger: TriggerSpec) -> str:
    return trigger.args.get("pack", "")


def reward_index(triggers: Sequence[TriggerSpec], pack_id: str) -> int | None:
    """Where the reward is that the page edits: the pack's first one."""
    for index, trigger in enumerate(triggers):
        if isinstance(trigger, ChannelPointTrigger) and pack_of(trigger) == pack_id:
            return index
    return None


def reward_of(triggers: Sequence[TriggerSpec], pack_id: str) -> PackReward | None:
    index = reward_index(triggers, pack_id)
    if index is None:
        return None
    return PackReward.model_validate(
        triggers[index].model_dump(include=set(PackReward.model_fields))
    )


def other_triggers(triggers: Sequence[TriggerSpec], pack_id: str) -> list[str]:
    """Names of everything that opens the pack besides the reward the page edits."""
    edited = reward_index(triggers, pack_id)
    return [
        trigger_name(trigger)
        for index, trigger in enumerate(triggers)
        if index != edited and pack_of(trigger) == pack_id
    ]


def with_rewards(
    triggers: Sequence[TriggerSpec], rewards: Mapping[str, PackReward | None]
) -> tuple[list[TriggerSpec], list[SettingsProblem]]:
    """``triggers`` with the reward of each given pack set (``None``: removed), and what is
    wrong with the given rewards (paths start with the pack's id). What the page doesn't edit
    (order, other args, *requires input*) stays."""
    changed: list[TriggerSpec | None] = list(triggers)
    problems: list[SettingsProblem] = []
    for pack_id, reward in rewards.items():
        index = reward_index(triggers, pack_id)
        if reward is None:
            if index is not None:
                changed[index] = None
            continue
        old = {"args": {"pack": pack_id}} if index is None else triggers[index].model_dump()
        try:
            trigger = ChannelPointTrigger.model_validate(old | reward.model_dump())
        except ValidationError as error:
            problems += [
                SettingsProblem(path=(pack_id, *e["loc"]), message=e["msg"]) for e in error.errors()
            ]
            continue
        if index is None:
            changed.append(trigger)
        else:
            changed[index] = trigger
    return [trigger for trigger in changed if trigger is not None], problems


def same_titles(
    rewards: Mapping[str, PackReward | None], all_triggers: Sequence[TriggerSpec]
) -> list[SettingsProblem]:
    """Rewards whose title another of the feature's rewards has too. Twitch refuses that, and
    ignores capitalization. ``all_triggers``: of every action, with ``rewards`` in them."""
    titles = [
        trigger.title.casefold()
        for trigger in all_triggers
        if isinstance(trigger, ChannelPointTrigger)
    ]
    return [
        SettingsProblem(path=(pack_id, "title"), message="Another reward has this title already")
        for pack_id, reward in rewards.items()
        if reward is not None and titles.count(reward.title.casefold()) > 1
    ]


def check_packs_left(
    triggers: Sequence[TriggerSpec], collection_id: str, collection: Collection
) -> None:
    """Raises :class:`ConfigError` if a trigger opens a pack that ``collection`` doesn't have
    (any more), saying what to do about it."""
    there = {f"{collection_id}/{pack.id}" for pack in collection.packs}
    for trigger in triggers:
        pack_id = pack_of(trigger)
        if collection_of(pack_id) == collection_id and pack_id not in there:
            where = (
                "Switch off Redeemable on the pack's page"
                if isinstance(trigger, ChannelPointTrigger)
                else "Remove it in the manager's settings"
            )
            raise ConfigError(
                f"{trigger_name(trigger)} opens the pack {pack_id!r}, which would be gone. "
                f"{where} first"
            )


def packs_without_trigger(
    collections: Mapping[str, Collection], triggers: Sequence[TriggerSpec]
) -> list[str]:
    """Ids of the packs no viewer can open."""
    opened = {pack_of(trigger) for trigger in triggers}
    ids = [f"{key}/{pack.id}" for key, content in collections.items() for pack in content.packs]
    return [pack_id for pack_id in ids if pack_id not in opened]
