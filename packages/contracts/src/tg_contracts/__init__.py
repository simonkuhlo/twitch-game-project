"""Shared message contracts: the only thing services and features share besides tg_runtime."""

from tg_contracts.generic import (
    ActionTriggerBinding,
    ActionTriggered,
    CompleteRedemption,
    ConnectionState,
    ConnectionStateChanged,
    CurrentScenarioRequested,
    CurrentSceneRequested,
    OperatorPromptCleared,
    OperatorPromptRaised,
    PlayCue,
    ScenarioChanged,
    SceneChanged,
    SendChatMessage,
    ServiceState,
    ServiceStateChanged,
    Viewer,
)
from tg_contracts.messages import Command, Event, Message
from tg_contracts.triggers import ChannelPointTrigger, ChatCommandTrigger, TriggerKind, TriggerSpec

__all__ = [
    "ActionTriggerBinding",
    "ActionTriggered",
    "ChannelPointTrigger",
    "ChatCommandTrigger",
    "Command",
    "CompleteRedemption",
    "ConnectionState",
    "ConnectionStateChanged",
    "CurrentScenarioRequested",
    "CurrentSceneRequested",
    "Event",
    "Message",
    "OperatorPromptCleared",
    "OperatorPromptRaised",
    "PlayCue",
    "ScenarioChanged",
    "SceneChanged",
    "SendChatMessage",
    "ServiceState",
    "ServiceStateChanged",
    "TriggerKind",
    "TriggerSpec",
    "Viewer",
]
