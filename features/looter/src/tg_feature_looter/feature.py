from pydantic import BaseModel, ConfigDict

from tg_contracts import ActionTriggered, CompleteRedemption
from tg_runtime import FeatureContext


class LooterSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    placeholder_item: str
    """Until the item pool exists (milestone 4), every chest contains this."""


def setup(ctx: FeatureContext[LooterSettings]) -> None:
    async def open_chest(event: ActionTriggered) -> None:
        item = ctx.settings.placeholder_item
        await ctx.play_cue("item_found", viewer=event.viewer.display_name, item=item)
        if event.redemption_id is not None:
            await ctx.publish(
                CompleteRedemption(redemption_id=event.redemption_id, outcome="fulfilled")
            )

    ctx.action("open_chest", open_chest)
