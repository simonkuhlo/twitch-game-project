"""Shared message contracts: the only thing services are allowed to share."""

from tg_contracts.messages import Command, Event, Message

__all__ = ["Command", "Event", "Message"]
