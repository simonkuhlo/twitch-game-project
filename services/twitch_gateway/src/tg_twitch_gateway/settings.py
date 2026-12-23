"""``config/twitch.toml``."""

from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCOPES = (
    "channel:read:redemptions",  # receive redemptions
    "channel:manage:redemptions",  # create/enable rewards, fulfill or refund redemptions
    "user:read:chat",  # receive chat messages
    "user:write:chat",  # send chat messages
)
"""What the gateway's code needs. Not configuration: changing it requires code changes."""

SHARED_CLIENT_ID: str | None = None
"""Client ID of the project's own Twitch application (client type *Public*), for everyone who
doesn't register one. ``None``: there is none yet, so ``client_id`` has to be configured."""


class TwitchSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    enabled: bool = False
    client_id: str | None = SHARED_CLIENT_ID
    """Client ID of the Twitch application (developer console, client type *Public*)."""
    command_prefix: str = Field(default="!", min_length=1, max_length=5)
    token_file: Path = Path("data/twitch-token.json")
    """Where the login is stored. Relative paths are relative to the current directory."""
    state_file: Path = Path("data/twitch.sqlite3")
    """Remembers handled redemptions and this app's rewards across restarts."""
    pending_redemptions: Literal["process", "refund", "ignore"] = "process"
    """What to do with redemptions of our rewards found waiting in Twitch's queue that this
    system never received (redeemed while it was down or disconnected): ``process`` them like
    new ones, ``refund`` them, or ``ignore`` them (they stay in the queue)."""
    redemption_history_days: int = Field(default=30, ge=1)
    """How long finished redemptions are remembered."""
    reconnect_seconds: float = Field(default=2.0, ge=0.1)
    """Wait before the first reconnect attempt; doubles after each failed one."""
    reconnect_max_seconds: float = Field(default=60.0, ge=0.1)
    """Longest wait between reconnect attempts."""

    # Endpoints. Only changed for testing, e.g. against the Twitch CLI mock server.
    auth_url: str = "https://id.twitch.tv/oauth2"
    api_url: str = "https://api.twitch.tv/helix"
    eventsub_url: str = "wss://eventsub.wss.twitch.tv/ws"
    eventsub_subscriptions_url: str | None = None
    """Where EventSub subscriptions are created. Default: ``<api_url>/eventsub/subscriptions``."""

    @model_validator(mode="after")
    def _client_id_when_enabled(self) -> Self:
        if self.enabled and not self.client_id:
            raise ValueError(
                "client_id is required when Twitch is enabled (see docs/guide/twitch.md)"
            )
        return self

    @property
    def subscriptions_url(self) -> str:
        return self.eventsub_subscriptions_url or f"{self.api_url}/eventsub/subscriptions"
