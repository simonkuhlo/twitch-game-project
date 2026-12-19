"""Planning a reward sync: what to create, update and disable on Twitch.

The rewards our app created are matched to the configured triggers by **title**
(case-insensitive, like Twitch itself). Rewards are never deleted, only disabled, so a
reward and its redemption history survive while its scenario isn't active.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from tg_contracts import ChannelPointTrigger
from tg_twitch_gateway.helix import CustomReward


@dataclass(frozen=True)
class Create:
    action: str
    trigger: ChannelPointTrigger


@dataclass(frozen=True)
class Update:
    """Bring an existing reward in line with its trigger, and enable it."""

    action: str
    trigger: ChannelPointTrigger
    reward_id: str


@dataclass(frozen=True)
class Keep:
    """Already exactly as configured and enabled."""

    action: str
    trigger: ChannelPointTrigger
    reward_id: str


@dataclass(frozen=True)
class Disable:
    reward: CustomReward


type Step = Create | Update | Keep | Disable


def plan_sync(
    wanted: Sequence[tuple[str, ChannelPointTrigger]], existing: Sequence[CustomReward]
) -> list[Step]:
    """``wanted``: (action, trigger) pairs that should be redeemable now."""
    by_title = {reward.title.casefold(): reward for reward in existing}
    steps: list[Step] = []
    used: set[str] = set()
    for action, trigger in wanted:
        reward = by_title.get(trigger.title.casefold())
        if reward is None:
            steps.append(Create(action, trigger))
            continue
        used.add(reward.id)
        if matches(reward, trigger):
            steps.append(Keep(action, trigger, reward.id))
        else:
            steps.append(Update(action, trigger, reward.id))
    steps.extend(Disable(r) for r in existing if r.id not in used and r.is_enabled)
    return steps


def reward_fields(trigger: ChannelPointTrigger) -> dict[str, Any]:
    """The Helix request body that creates or updates a reward to match ``trigger``."""
    fields: dict[str, Any] = {
        "title": trigger.title,
        "cost": trigger.cost,
        "prompt": trigger.prompt,
        "is_enabled": True,
        "is_user_input_required": trigger.requires_input,
        "is_global_cooldown_enabled": trigger.cooldown_seconds is not None,
        # Redemptions must wait in the queue, otherwise they can't be fulfilled or refunded.
        "should_redemptions_skip_request_queue": False,
    }
    if trigger.cooldown_seconds is not None:
        fields["global_cooldown_seconds"] = trigger.cooldown_seconds
    if trigger.background_color is not None:
        fields["background_color"] = trigger.background_color
    return fields


def matches(reward: CustomReward, trigger: ChannelPointTrigger) -> bool:
    cooldown = reward.global_cooldown_setting
    reward_cooldown = cooldown.global_cooldown_seconds if cooldown and cooldown.is_enabled else None
    return (
        reward.is_enabled
        and reward.title == trigger.title
        and reward.cost == trigger.cost
        and reward.prompt == trigger.prompt
        and reward.is_user_input_required == trigger.requires_input
        and reward_cooldown == trigger.cooldown_seconds
        and (
            trigger.background_color is None
            or reward.background_color.casefold() == trigger.background_color.casefold()
        )
    )
