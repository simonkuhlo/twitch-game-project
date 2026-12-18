"""Base types for everything that travels over the bus.

Every concrete message is a subclass of either :class:`Event` or :class:`Command`.
Messages are immutable and validated by Pydantic, so they can be serialized to JSON
should the bus ever cross a process boundary.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


def _utc_now() -> datetime:
    return datetime.now(UTC)


class Message(BaseModel):
    """Common base of events and commands. Not meant to be published directly."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    message_id: UUID = Field(default_factory=uuid4)
    created_at: datetime = Field(default_factory=_utc_now)


class Event(Message):
    """Something that has happened. Named in past tense, e.g. ``ChestOpened``.

    Any number of services may subscribe; the publisher does not know who listens.
    """


class Command(Message):
    """A request for one service to do something. Named imperatively, e.g. ``SetRewardEnabled``.

    Exactly one service is expected to handle each command type.
    """
