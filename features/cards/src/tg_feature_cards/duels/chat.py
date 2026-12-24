"""What duels read from chat, and what they send back to Twitch."""

from tg_contracts import ActionTriggered, CompleteRedemption, SendChatMessage
from tg_feature_cards.chat import fit_chat_message
from tg_feature_cards.settings import CardsSettings
from tg_runtime import FeatureContext


def target_login(user_input: str | None) -> str | None:
    """``"@Bob some words"`` → ``"bob"``; nothing → ``None`` (an open challenge)."""
    words = (user_input or "").split()
    if not words:
        return None
    return words[0].removeprefix("@").lower() or None


class DuelChat:
    """Chat messages, and the outcome of the redemptions that paid for duels."""

    def __init__(self, ctx: FeatureContext[CardsSettings]) -> None:
        self._ctx = ctx

    async def say(self, text: str, event: ActionTriggered | None = None) -> None:
        """Post ``text``, as a reply to the message behind ``event`` if there is one."""
        reply_to = event.chat_message_id if event else None
        await self._ctx.publish(
            SendChatMessage(text=fit_chat_message(text), reply_to_message_id=reply_to)
        )

    async def fulfill(self, redemption_id: str | None) -> None:
        """The viewer got their duel. Without a redemption there is nothing to do."""
        if redemption_id is not None:
            await self._ctx.publish(
                CompleteRedemption(redemption_id=redemption_id, outcome="fulfilled")
            )

    async def refund(self, redemption_id: str | None) -> None:
        """The viewer got no duel. Without a redemption there is nothing to do."""
        if redemption_id is not None:
            await self._ctx.publish(
                CompleteRedemption(redemption_id=redemption_id, outcome="canceled")
            )
