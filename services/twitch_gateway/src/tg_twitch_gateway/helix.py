"""A small client for the parts of the Twitch Helix API the gateway uses.

Every request carries two headers: ``Client-Id`` (our app) and ``Authorization: Bearer
<token>`` (the broadcaster's login). A 401 means the access token expired: refresh it
and retry once.

API reference: https://dev.twitch.tv/docs/api/reference/
"""

import logging
from typing import Any, Literal

import httpx2
from pydantic import BaseModel, ConfigDict

from tg_twitch_gateway.auth import UNAUTHORIZED, TwitchAuth, error_message, is_temporary

logger = logging.getLogger(__name__)


class TwitchApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message

    @property
    def temporary(self) -> bool:
        """Whether the same request can succeed later."""
        return is_temporary(self.status)


class GlobalCooldown(BaseModel):
    model_config = ConfigDict(frozen=True)

    is_enabled: bool
    global_cooldown_seconds: int


class CustomReward(BaseModel):
    """A channel point reward as Helix returns it (only the fields we compare)."""

    model_config = ConfigDict(frozen=True)

    id: str
    title: str
    cost: int
    prompt: str = ""
    is_enabled: bool
    is_user_input_required: bool = False
    background_color: str = ""
    global_cooldown_setting: GlobalCooldown | None = None


class DropReason(BaseModel):
    message: str


class SentMessage(BaseModel):
    is_sent: bool
    drop_reason: DropReason | None = None


type RedemptionStatus = Literal["FULFILLED", "CANCELED"]


class RedeemedReward(BaseModel):
    id: str


class Redemption(BaseModel):
    """A redemption as Helix lists it (only the fields we use)."""

    id: str
    user_id: str
    user_login: str
    user_name: str
    user_input: str = ""
    status: str
    """``UNFULFILLED``, ``FULFILLED`` or ``CANCELED``."""
    redeemed_at: str
    reward: RedeemedReward


class ChannelUser(BaseModel):
    display_name: str
    broadcaster_type: str
    """``partner``, ``affiliate`` or empty."""


class Helix:
    def __init__(self, http: httpx2.AsyncClient, auth: TwitchAuth, api_url: str) -> None:
        self._http = http
        self._auth = auth
        self._api_url = api_url

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Send a request (``url`` may be a path below the API URL) and return the JSON body."""
        if url.startswith("/"):
            url = self._api_url + url
        for attempt in range(2):
            token = self._auth.access_token
            response = await self._http.request(
                method,
                url,
                params=params,
                json=json,
                headers={"Client-Id": self._auth.client_id, "Authorization": f"Bearer {token}"},
            )
            if response.status_code == UNAUTHORIZED and attempt == 0:
                try:
                    await self._auth.refresh(token)
                except httpx2.HTTPStatusError as error:
                    raise TwitchApiError(
                        error.response.status_code,
                        f"can't renew the login: {error_message(error.response)}",
                    ) from error
                continue
            if not response.is_success:
                raise TwitchApiError(response.status_code, error_message(response))
            return response.json() if response.content else {}
        raise AssertionError("unreachable")

    async def get_me(self) -> ChannelUser:
        """The account that is signed in."""
        body = await self.request("GET", "/users")
        return ChannelUser.model_validate(body["data"][0])

    # --- Channel point rewards -------------------------------------------------

    async def get_manageable_rewards(self, broadcaster_id: str) -> list[CustomReward]:
        """Rewards our client ID created: the only ones we may change."""
        body = await self.request(
            "GET",
            "/channel_points/custom_rewards",
            params={"broadcaster_id": broadcaster_id, "only_manageable_rewards": "true"},
        )
        return [CustomReward.model_validate(item) for item in body["data"]]

    async def create_reward(self, broadcaster_id: str, fields: dict[str, Any]) -> CustomReward:
        body = await self.request(
            "POST",
            "/channel_points/custom_rewards",
            params={"broadcaster_id": broadcaster_id},
            json=fields,
        )
        return CustomReward.model_validate(body["data"][0])

    async def update_reward(
        self, broadcaster_id: str, reward_id: str, fields: dict[str, Any]
    ) -> CustomReward:
        body = await self.request(
            "PATCH",
            "/channel_points/custom_rewards",
            params={"broadcaster_id": broadcaster_id, "id": reward_id},
            json=fields,
        )
        return CustomReward.model_validate(body["data"][0])

    async def update_redemption(
        self, broadcaster_id: str, reward_id: str, redemption_id: str, status: RedemptionStatus
    ) -> None:
        """Mark an unfulfilled redemption fulfilled, or canceled (which refunds the points)."""
        await self.request(
            "PATCH",
            "/channel_points/custom_rewards/redemptions",
            params={"broadcaster_id": broadcaster_id, "reward_id": reward_id, "id": redemption_id},
            json={"status": status},
        )

    async def get_unfulfilled_redemptions(
        self, broadcaster_id: str, reward_id: str
    ) -> list[Redemption]:
        """Redemptions of one of our rewards still waiting in the queue, oldest first."""
        found: list[Redemption] = []
        cursor: str | None = None
        while True:
            params = {
                "broadcaster_id": broadcaster_id,
                "reward_id": reward_id,
                "status": "UNFULFILLED",
                "sort": "OLDEST",
                "first": "50",
            }
            if cursor:
                params["after"] = cursor
            body = await self.request(
                "GET", "/channel_points/custom_rewards/redemptions", params=params
            )
            found.extend(Redemption.model_validate(item) for item in body["data"])
            cursor = body.get("pagination", {}).get("cursor")
            if not cursor or not body["data"]:
                return found

    # --- Chat ------------------------------------------------------------------

    async def send_chat_message(
        self, broadcaster_id: str, sender_id: str, text: str, reply_to: str | None
    ) -> None:
        fields: dict[str, Any] = {
            "broadcaster_id": broadcaster_id,
            "sender_id": sender_id,
            "message": text,
        }
        if reply_to is not None:
            fields["reply_parent_message_id"] = reply_to
        body = await self.request("POST", "/chat/messages", json=fields)
        result = SentMessage.model_validate(body["data"][0])
        if not result.is_sent:
            reason = result.drop_reason.message if result.drop_reason else "no reason given"
            logger.warning("Twitch dropped a chat message: %s", reason)

    # --- EventSub --------------------------------------------------------------

    async def subscribe(
        self,
        subscriptions_url: str,
        session_id: str,
        event_type: str,
        version: str,
        condition: dict[str, str],
    ) -> None:
        await self.request(
            "POST",
            subscriptions_url,
            json={
                "type": event_type,
                "version": version,
                "condition": condition,
                "transport": {"method": "websocket", "session_id": session_id},
            },
        )
