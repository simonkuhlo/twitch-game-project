"""Trigger specs: the ways a viewer can start an action.

Triggers are declared in configuration, per action. Gateways read them to set up the
matching thing on their platform (e.g. a channel point reward on Twitch).
New trigger kinds are added here as another member of the :data:`TriggerSpec` union.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class _TriggerBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    args: dict[str, str] = {}
    """Passed to the action's handler in ``ActionTriggered.args``, so one action can have
    several triggers that do slightly different things (e.g. ``{ pack = "starter" }``)."""


class ChannelPointTrigger(_TriggerBase):
    """A Twitch channel point reward."""

    kind: Literal["channel_points"] = "channel_points"
    title: str = Field(min_length=1, max_length=45)
    cost: int = Field(ge=1)
    prompt: str = Field(default="", max_length=200)
    requires_input: bool = False
    cooldown_seconds: int | None = Field(default=None, ge=1)
    background_color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")


class ChatCommandTrigger(_TriggerBase):
    """A chat command, written without the prefix (``inventory`` for ``!inventory``)."""

    kind: Literal["chat_command"] = "chat_command"
    command: str = Field(pattern=r"^[a-z0-9_]+$")


type TriggerSpec = Annotated[ChannelPointTrigger | ChatCommandTrigger, Field(discriminator="kind")]
"""Any trigger. The ``kind`` field tells Pydantic which model to use when parsing config."""

type TriggerKind = Literal["channel_points", "chat_command", "dev"]
"""Where an :class:`ActionTriggered` came from. ``dev`` is used by developer tooling."""
