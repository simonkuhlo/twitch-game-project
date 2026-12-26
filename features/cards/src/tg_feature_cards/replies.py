"""What the feature sends back to Twitch: chat messages and the outcome of redemptions."""

from tg_contracts import ActionTriggered, CompleteRedemption, SendChatMessage
from tg_feature_cards.chat import fit_chat_message
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext


class Replies:
    """Chat messages, and the outcome of the redemptions that paid for duels or boss fights."""

    def __init__(self, ctx: FeatureContext[CardsSettings]) -> None:
        self._ctx = ctx

    async def say(self, text: str, event: ActionTriggered | None = None) -> None:
        """Post ``text``, as a reply to the message behind ``event`` if there is one."""
        reply_to = event.chat_message_id if event else None
        await self._ctx.publish(
            SendChatMessage(text=fit_chat_message(text), reply_to_message_id=reply_to)
        )

    async def fulfill(self, redemption_id: str | None) -> None:
        """The viewer got what they paid for. Without a redemption there is nothing to do."""
        if redemption_id is not None:
            await self._ctx.publish(
                CompleteRedemption(redemption_id=redemption_id, outcome="fulfilled")
            )

    async def refund(self, redemption_id: str | None) -> None:
        """The viewer didn't get it. Without a redemption there is nothing to do."""
        if redemption_id is not None:
            await self._ctx.publish(
                CompleteRedemption(redemption_id=redemption_id, outcome="canceled")
            )
