from tg_contracts import ChannelPointTrigger
from tg_twitch_gateway.helix import CustomReward, GlobalCooldown
from tg_twitch_gateway.rewards import (
    Create,
    Disable,
    Keep,
    Update,
    matches,
    plan_sync,
    reward_fields,
)

CHEST = ChannelPointTrigger(title="Open chest", cost=500, prompt="p", cooldown_seconds=30)


def reward(reward_id: str, title: str, *, enabled: bool = True, cost: int = 500) -> CustomReward:
    return CustomReward(
        id=reward_id,
        title=title,
        cost=cost,
        prompt="p",
        is_enabled=enabled,
        background_color="#9147FF",
        global_cooldown_setting=GlobalCooldown(is_enabled=True, global_cooldown_seconds=30),
    )


def test_creates_missing_rewards():
    assert plan_sync([("a.x", CHEST)], []) == [Create("a.x", CHEST)]


def test_keeps_matching_reward_and_matches_title_case_insensitively():
    assert plan_sync([("a.x", CHEST)], [reward("1", "Open chest")]) == [Keep("a.x", CHEST, "1")]
    assert plan_sync([("a.x", CHEST)], [reward("1", "OPEN CHEST")]) == [Update("a.x", CHEST, "1")]


def test_updates_disabled_or_changed_rewards():
    assert plan_sync([("a.x", CHEST)], [reward("1", "Open chest", enabled=False)]) == [
        Update("a.x", CHEST, "1")
    ]
    assert plan_sync([("a.x", CHEST)], [reward("1", "Open chest", cost=1)]) == [
        Update("a.x", CHEST, "1")
    ]


def test_disables_enabled_rewards_that_are_not_wanted():
    other = reward("2", "Old reward")
    off = reward("3", "Already off", enabled=False)
    assert plan_sync([], [other, off]) == [Disable(other)]


def test_reward_fields_keep_redemptions_in_the_queue():
    fields = reward_fields(CHEST)
    assert fields["should_redemptions_skip_request_queue"] is False
    assert fields["is_global_cooldown_enabled"] is True
    assert fields["global_cooldown_seconds"] == 30
    assert "background_color" not in fields


def test_background_color_only_compared_when_configured():
    colored = CHEST.model_copy(update={"background_color": "#FF0000"})
    assert matches(reward("1", "Open chest"), CHEST)
    assert not matches(reward("1", "Open chest"), colored)
