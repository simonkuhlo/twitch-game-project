"""Tests against a fake Twitch: the HTTP endpoints the gateway uses and an EventSub server."""

import asyncio
import itertools
import json
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx2
import pytest
from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve

from tg_contracts import (
    ActionTriggerBinding,
    ActionTriggered,
    BroadcasterIdentified,
    BroadcasterRequested,
    ChannelPointTrigger,
    ChatCommandTrigger,
    CompleteRedemption,
    ConnectionStateChanged,
    CurrentScenarioRequested,
    Event,
    OperatorPromptCleared,
    OperatorPromptRaised,
    ScenarioChanged,
    SendChatMessage,
)
from tg_runtime import InMemoryBus, Supervisor
from tg_twitch_gateway import TwitchGateway, TwitchSettings
from tg_twitch_gateway.auth import Token, TokenStore, TwitchAuth, TwitchAuthError, TwitchUser
from tg_twitch_gateway.helix import Helix
from tg_twitch_gateway.ledger import Ledger, RewardTarget
from tg_twitch_gateway.service import CHAT_MESSAGE, REDEMPTION_ADDED

BROADCASTER = "42"
SCOPES = [
    "channel:read:redemptions",
    "channel:manage:redemptions",
    "user:read:chat",
    "user:write:chat",
]


class FakeTwitchApi:
    def __init__(self) -> None:
        self.valid_tokens = {"good"}
        self.token_client_id = "cid"
        """The application the tokens belong to."""
        self.confidential = False
        """The application has the client type *Confidential*: no refresh without a secret."""
        self.broadcaster_type = "affiliate"
        self.unknown_client = False
        self.refresh_tokens = {"refresh-1": "good"}
        self.device_polls_until_confirmed = 1
        self.rewards: dict[str, dict[str, Any]] = {}
        self.redemption_updates: list[tuple[str, str, str]] = []
        self.queue: list[dict[str, Any]] = []
        """Unfulfilled redemptions, as Helix lists them."""
        self.offline = False
        """Every request fails as if the network were down."""
        self.failures: dict[str, list[int]] = {}
        """Path → HTTP statuses of the next requests to it (0: answer normally)."""
        self.chat_messages: list[dict[str, Any]] = []
        self.subscriptions: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self.unsupported_events: set[str] = set()
        self._ids = itertools.count(1)

    @property
    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handle)

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        path = request.url.path
        if self.offline:
            raise httpx2.ConnectError("network is down", request=request)
        self.calls.append(f"{request.method} {path}")
        if self.failures.get(path) and (status := self.failures[path].pop(0)):
            return httpx2.Response(status, json={"status": status, "message": "try later"})
        if path.startswith("/oauth2/"):
            return self._oauth(path, request)
        if (
            request.headers.get("Authorization", "").removeprefix("Bearer ")
            not in self.valid_tokens
        ):
            return httpx2.Response(401, json={"status": 401, "message": "Invalid OAuth token"})
        return self._helix(request.method, path, dict(request.url.params), request)

    def _oauth(self, path: str, request: httpx2.Request) -> httpx2.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if path == "/oauth2/validate":
            token = request.headers["Authorization"].removeprefix("OAuth ")
            if token not in self.valid_tokens:
                return httpx2.Response(401, json={"status": 401, "message": "invalid access token"})
            return httpx2.Response(
                200,
                json={
                    "client_id": self.token_client_id,
                    "login": "streamer",
                    "user_id": BROADCASTER,
                    "scopes": SCOPES,
                },
            )
        if path == "/oauth2/device" and self.unknown_client:
            return httpx2.Response(400, json={"status": 400, "message": "invalid client"})
        if path == "/oauth2/device":
            return httpx2.Response(
                200,
                json={
                    "device_code": "dev-code",
                    "user_code": "ABCD1234",
                    "verification_uri": "https://www.twitch.tv/activate?device-code=ABCD1234",
                    "interval": 0,
                    "expires_in": 1800,
                },
            )
        if path == "/oauth2/token" and form["grant_type"] == "refresh_token":
            if self.confidential:
                return httpx2.Response(
                    400, json={"status": 400, "message": "missing client secret"}
                )
            if form["refresh_token"] not in self.refresh_tokens:
                return httpx2.Response(
                    400, json={"status": 400, "message": "Invalid refresh token"}
                )
            del self.refresh_tokens[form["refresh_token"]]  # one-time use, like Twitch
            return self._issue("refreshed")
        if path == "/oauth2/token":
            if self.device_polls_until_confirmed > 0:
                self.device_polls_until_confirmed -= 1
                return httpx2.Response(
                    400, json={"status": 400, "message": "authorization_pending"}
                )
            return self._issue("from-device")
        return httpx2.Response(404)

    def _issue(self, access: str) -> httpx2.Response:
        self.valid_tokens.add(access)
        refresh = f"refresh-{next(self._ids) + 100}"
        self.refresh_tokens[refresh] = access
        return httpx2.Response(
            200,
            json={
                "access_token": access,
                "refresh_token": refresh,
                "scope": SCOPES,
                "expires_in": 14000,
            },
        )

    def _helix(
        self, method: str, path: str, params: dict[str, str], request: httpx2.Request
    ) -> httpx2.Response:
        body: dict[str, Any] = json.loads(request.content) if request.content else {}
        match method, path:
            case "GET", "/helix/users":
                user = {"display_name": "Streamer", "broadcaster_type": self.broadcaster_type}
                return httpx2.Response(200, json={"data": [user]})
            case "GET", "/helix/channel_points/custom_rewards":
                return httpx2.Response(200, json={"data": list(self.rewards.values())})
            case "POST", "/helix/channel_points/custom_rewards":
                if any(
                    r["title"].casefold() == body["title"].casefold() for r in self.rewards.values()
                ):
                    return httpx2.Response(
                        400, json={"message": "CREATE_CUSTOM_REWARD_DUPLICATE_REWARD"}
                    )
                reward = self._reward(f"reward-{next(self._ids)}", body)
                self.rewards[reward["id"]] = reward
                return httpx2.Response(200, json={"data": [reward]})
            case "PATCH", "/helix/channel_points/custom_rewards":
                reward = self.rewards[params["id"]]
                reward.update(self._reward(reward["id"], {**self._flat(reward), **body}))
                return httpx2.Response(200, json={"data": [reward]})
            case "GET", "/helix/channel_points/custom_rewards/redemptions":
                assert params["status"] == "UNFULFILLED"
                data = [r for r in self.queue if r["reward"]["id"] == params["reward_id"]]
                return httpx2.Response(200, json={"data": data, "pagination": {}})
            case "PATCH", "/helix/channel_points/custom_rewards/redemptions":
                self.redemption_updates.append((params["reward_id"], params["id"], body["status"]))
                self.queue = [r for r in self.queue if r["id"] != params["id"]]
                return httpx2.Response(200, json={"data": [{}]})
            case "POST", "/helix/chat/messages":
                self.chat_messages.append(body)
                return httpx2.Response(200, json={"data": [{"message_id": "m", "is_sent": True}]})
            case "POST", "/helix/eventsub/subscriptions":
                if body["type"] in self.unsupported_events:  # like the Twitch CLI mock server
                    message = (
                        "The combination of values in the type and version fields is not valid"
                    )
                    return httpx2.Response(400, json={"status": 400, "message": message})
                self.subscriptions.append(body)
                return httpx2.Response(202, json={"data": [{"id": "sub", "status": "enabled"}]})
            case _:
                return httpx2.Response(404)

    @staticmethod
    def _reward(reward_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        """Helix's response shape for a reward."""
        return {
            "id": reward_id,
            "title": fields["title"],
            "cost": fields["cost"],
            "prompt": fields.get("prompt", ""),
            "is_enabled": fields.get("is_enabled", True),
            "is_user_input_required": fields.get("is_user_input_required", False),
            "background_color": fields.get("background_color", "#9147FF"),
            "global_cooldown_setting": {
                "is_enabled": fields.get("is_global_cooldown_enabled", False),
                "global_cooldown_seconds": fields.get("global_cooldown_seconds", 0),
            },
        }

    @staticmethod
    def _flat(reward: dict[str, Any]) -> dict[str, Any]:
        """A stored reward back in request-body form, so PATCH can merge into it."""
        cooldown = reward["global_cooldown_setting"]
        return {
            **reward,
            "is_global_cooldown_enabled": cooldown["is_enabled"],
            "global_cooldown_seconds": cooldown["global_cooldown_seconds"],
        }

    def enabled_titles(self) -> list[str]:
        return [r["title"] for r in self.rewards.values() if r["is_enabled"]]


class FakeEventSub:
    def __init__(self) -> None:
        self.clients: list[ServerConnection] = []
        self.sessions = 0
        self.url = ""
        self._ids = itertools.count(1)

    async def handle(self, connection: ServerConnection) -> None:
        self.sessions += 1
        session = {"id": f"session-{self.sessions}", "keepalive_timeout_seconds": 10}
        await connection.send(self._message("session_welcome", {"session": session}))
        self.clients.append(connection)
        try:
            await connection.wait_closed()
        finally:
            self.clients.remove(connection)

    async def notify(
        self, event_type: str, event: dict[str, Any], *, message_id: str | None = None
    ) -> None:
        payload = {"subscription": {"type": event_type, "version": "1"}, "event": event}
        for client in self.clients:
            await client.send(self._message("notification", payload, message_id))

    async def ask_to_reconnect(self) -> None:
        session = {"id": "old", "reconnect_url": self.url}
        for client in list(self.clients):
            await client.send(self._message("session_reconnect", {"session": session}))

    def _message(
        self, message_type: str, payload: dict[str, Any], message_id: str | None = None
    ) -> str:
        metadata = {
            "message_id": message_id or f"msg-{next(self._ids)}",
            "message_type": message_type,
        }
        return json.dumps({"metadata": metadata, "payload": payload})


@asynccontextmanager
async def eventsub_server() -> AsyncGenerator[FakeEventSub]:
    fake = FakeEventSub()
    async with serve(fake.handle, "127.0.0.1", 0) as server:
        fake.url = f"ws://127.0.0.1:{server.sockets[0].getsockname()[1]}/ws"
        yield fake


def redemption(redemption_id: str, reward_id: str, user_input: str = "") -> dict[str, Any]:
    return {
        "id": redemption_id,
        "broadcaster_user_id": BROADCASTER,
        "user_id": "7",
        "user_login": "alice",
        "user_name": "Alice",
        "user_input": user_input,
        "status": "unfulfilled",
        "reward": {"id": reward_id, "title": "x", "cost": 1, "prompt": ""},
        "redeemed_at": "2026-12-18T12:00:00Z",
    }


def chat_message(text: str, message_id: str = "chat-1") -> dict[str, Any]:
    return {
        "broadcaster_user_id": BROADCASTER,
        "chatter_user_id": "7",
        "chatter_user_login": "alice",
        "chatter_user_name": "Alice",
        "message_id": message_id,
        "message": {"text": text, "fragments": []},
    }


# --- Tests -----------------------------------------------------------------------


def settings(
    tmp_path: Path, eventsub_url: str = "ws://127.0.0.1:9/ws", **overrides: Any
) -> TwitchSettings:
    return TwitchSettings(
        **overrides,
        enabled=True,
        client_id="cid",
        token_file=tmp_path / "token.json",
        state_file=tmp_path / "twitch.sqlite3",
        reconnect_seconds=0.1,
        reconnect_max_seconds=0.2,
        auth_url="https://id.test/oauth2",
        api_url="https://api.test/helix",
        eventsub_url=eventsub_url,
    )


def store_token(tmp_path: Path, access: str = "good", refresh: str = "refresh-1") -> None:
    TokenStore(tmp_path / "token.json").save(
        Token(access_token=access, refresh_token=refresh, scopes=tuple(SCOPES))
    )


OPEN_CHEST = ChannelPointTrigger(
    title="Open chest", cost=500, prompt="Find an item", args={"chest": "wooden"}
)
LOBBY = ScenarioChanged(
    scenario="lobby",
    actions=("looter.open_chest", "looter.show_inventory"),
    bindings=(
        ActionTriggerBinding(action="looter.open_chest", trigger=OPEN_CHEST),
        ActionTriggerBinding(
            action="looter.show_inventory",
            trigger=ChatCommandTrigger(command="inventory", args={"sort": "rarity"}),
        ),
    ),
)
NOTHING = ScenarioChanged(scenario=None, actions=(), bindings=())


HANG_GUARD = 30
"""Seconds before a wait gives up. Only a guard against hangs, not a deadline: a slow CI
runner can take seconds to create the SQLite ledger, so tests wait for events instead."""


async def wait_for(condition: Callable[[], object]) -> None:
    async with asyncio.timeout(HANG_GUARD):
        while not condition():  # noqa: ASYNC110 - polling is simplest in tests
            await asyncio.sleep(0.01)


@asynccontextmanager
async def running_gateway(
    tmp_path: Path, api: FakeTwitchApi, **overrides: Any
) -> AsyncGenerator[tuple[InMemoryBus, FakeEventSub, list[ActionTriggered]]]:
    async with eventsub_server() as eventsub:
        bus = InMemoryBus()
        triggered: list[ActionTriggered] = []

        async def record(event: ActionTriggered) -> None:
            triggered.append(event)

        async def answer_scenario_request(_: CurrentScenarioRequested) -> None:
            await bus.publish(LOBBY)

        bus.subscribe(ActionTriggered, record)
        bus.subscribe(CurrentScenarioRequested, answer_scenario_request)  # stands in for the game
        gateway = TwitchGateway(
            bus, settings(tmp_path, eventsub.url, **overrides), transport=api.transport
        )
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        try:
            async with asyncio.timeout(HANG_GUARD):
                await gateway.listening.wait()
                await gateway.caught_up.wait()  # the first catch-up runs right after
            yield bus, eventsub, triggered
        finally:
            await supervisor.stop_all()


async def test_requests_scenario_and_creates_its_rewards(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api):
        assert api.enabled_titles() == ["Open chest"]
        reward = next(iter(api.rewards.values()))
        assert reward["cost"] == 500
        assert reward["prompt"] == "Find an item"
        types = sorted(s["type"] for s in api.subscriptions)
        assert types == sorted([CHAT_MESSAGE, REDEMPTION_ADDED])
        assert all(s["transport"]["session_id"] == "session-1" for s in api.subscriptions)

    assert api.enabled_titles() == [], "rewards are disabled when the gateway stops"


async def test_announces_the_broadcaster_on_sign_in_and_on_request(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with eventsub_server() as eventsub:
        bus = InMemoryBus()
        announced: list[BroadcasterIdentified] = []

        async def record(event: BroadcasterIdentified) -> None:
            announced.append(event)

        bus.subscribe(BroadcasterIdentified, record)
        gateway = TwitchGateway(bus, settings(tmp_path, eventsub.url), transport=api.transport)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        try:
            async with asyncio.timeout(HANG_GUARD):
                await gateway.listening.wait()
            await bus.publish(BroadcasterRequested())
            await wait_for(lambda: len(announced) == 2)
        finally:
            await supervisor.stop_all()

    assert {e.broadcaster.id for e in announced} == {BROADCASTER}
    assert announced[0].broadcaster.login == "streamer"
    assert announced[0].broadcaster.display_name == "Streamer"
    assert announced[0].channel_points is True


async def test_login_prompt_is_raised_and_cleared(tmp_path: Path):
    api = FakeTwitchApi()  # no stored token: the device code flow runs
    bus = InMemoryBus()
    prompts: list[OperatorPromptRaised | OperatorPromptCleared] = []

    async def record(event: Event) -> None:
        if isinstance(event, OperatorPromptRaised | OperatorPromptCleared):
            prompts.append(event)

    bus.subscribe(Event, record)
    async with eventsub_server() as eventsub:
        gateway = TwitchGateway(bus, settings(tmp_path, eventsub.url), transport=api.transport)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        try:
            async with asyncio.timeout(HANG_GUARD):
                await gateway.listening.wait()
        finally:
            await supervisor.stop_all()

    raised, cleared = prompts
    assert isinstance(raised, OperatorPromptRaised)
    assert "ABCD1234" in raised.text
    assert raised.url is not None
    assert isinstance(cleared, OperatorPromptCleared)
    assert cleared.key == raised.key


async def test_scenario_without_the_reward_disables_it(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, _, _):
        await bus.publish(NOTHING)
        assert api.enabled_titles() == []
        assert len(api.rewards) == 1, "disabled, not deleted"

        await bus.publish(LOBBY)
        assert api.enabled_titles() == ["Open chest"]
        assert len(api.rewards) == 1, "the existing reward is reused"


async def test_changed_trigger_updates_existing_reward(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, _, _):
        cheaper = OPEN_CHEST.model_copy(update={"cost": 100, "cooldown_seconds": 30})
        await bus.publish(
            LOBBY.model_copy(
                update={
                    "bindings": (ActionTriggerBinding(action="looter.open_chest", trigger=cheaper),)
                }
            )
        )
        reward = next(iter(api.rewards.values()))
        assert reward["cost"] == 100
        assert reward["global_cooldown_setting"] == {
            "is_enabled": True,
            "global_cooldown_seconds": 30,
        }


async def test_redemption_becomes_action_and_can_be_fulfilled(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id, "hi"))
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-2", "someone-elses-reward"))
        await wait_for(lambda: triggered)

        [event] = triggered
        assert event.action == "looter.open_chest"
        assert event.source == "channel_points"
        assert event.redemption_id == "r-1"
        assert event.user_input == "hi"
        assert event.viewer.display_name == "Alice"
        assert event.args == {"chest": "wooden"}

        await bus.publish(CompleteRedemption(redemption_id="r-1", outcome="fulfilled"))
        assert api.redemption_updates == [(reward_id, "r-1", "FULFILLED")]


async def test_canceled_redemption_is_refunded(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id))
        await wait_for(lambda: triggered)
        await bus.publish(CompleteRedemption(redemption_id="r-1", outcome="canceled"))
        assert api.redemption_updates == [(reward_id, "r-1", "CANCELED")]


async def test_a_redemption_after_its_reward_was_disabled_still_reaches_the_game(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        await bus.publish(NOTHING)
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id))
        await wait_for(lambda: triggered)  # the game host refunds what isn't available

        assert triggered[0].action == "looter.open_chest"
        assert triggered[0].redemption_id == "r-1"


async def test_duplicate_notifications_are_handled_once(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        for _ in range(2):
            await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id), message_id="same")
        # Twitch can also resend with a new message id: the ledger catches that one.
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id), message_id="other")
        await eventsub.notify(CHAT_MESSAGE, chat_message("!inventory"))  # a later marker
        await wait_for(lambda: len(triggered) == 2)
        await asyncio.sleep(0.05)
        assert sorted(e.source for e in triggered) == ["channel_points", "chat_command"]


async def test_chat_commands_become_actions(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        await eventsub.notify(CHAT_MESSAGE, chat_message("hello everyone"))
        await eventsub.notify(CHAT_MESSAGE, chat_message("!unknown"))
        await eventsub.notify(CHAT_MESSAGE, chat_message("!Inventory  please ", "chat-9"))
        await wait_for(lambda: triggered)

        [event] = triggered
        assert event.action == "looter.show_inventory"
        assert event.source == "chat_command"
        assert event.user_input == "please"
        assert event.chat_message_id == "chat-9"
        assert event.redemption_id is None
        assert event.args == {"sort": "rarity"}


async def test_a_chat_command_of_two_actions_goes_to_the_first(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    api = FakeTwitchApi()
    store_token(tmp_path)
    second = ActionTriggerBinding(
        action="looter.other", trigger=ChatCommandTrigger(command="inventory")
    )
    async with running_gateway(tmp_path, api) as (bus, eventsub, triggered):
        await bus.publish(
            ScenarioChanged(
                scenario="lobby",
                actions=(*LOBBY.actions, "looter.other"),
                bindings=(*LOBBY.bindings, second),
            )
        )
        await eventsub.notify(CHAT_MESSAGE, chat_message("!inventory"))
        await wait_for(lambda: triggered)

        assert [event.action for event in triggered] == ["looter.show_inventory"]
        assert "looter.other doesn't get it" in caplog.text


async def test_sends_chat_messages_as_the_broadcaster(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, _, _):
        await bus.publish(SendChatMessage(text="Alice has 3 items", reply_to_message_id="chat-9"))
    assert api.chat_messages == [
        {
            "broadcaster_id": BROADCASTER,
            "sender_id": BROADCASTER,
            "message": "Alice has 3 items",
            "reply_parent_message_id": "chat-9",
        }
    ]


async def test_rejected_subscription_does_not_stop_the_others(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    api = FakeTwitchApi()
    api.unsupported_events.add(CHAT_MESSAGE)
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        assert [s["type"] for s in api.subscriptions] == [REDEMPTION_ADDED]
        assert "chat commands won't work" in caplog.text

        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", next(iter(api.rewards))))
        await wait_for(lambda: triggered)


async def test_follows_session_reconnect_without_resubscribing(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        await eventsub.ask_to_reconnect()
        await wait_for(lambda: eventsub.sessions == 2 and len(eventsub.clients) == 1)
        assert len(api.subscriptions) == 2, "subscriptions move with the session"

        await eventsub.notify(CHAT_MESSAGE, chat_message("!inventory"))
        await wait_for(lambda: triggered)


async def test_reconnects_and_resubscribes_after_connection_loss(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, _):
        await eventsub.clients[0].close()
        await wait_for(lambda: eventsub.sessions == 2 and len(api.subscriptions) == 4)


# --- Hardening: restarts, missed redemptions, network loss ----------------------------


def queued(redemption_id: str, reward_id: str) -> dict[str, Any]:
    """A redemption as Helix lists it (status in capitals, unlike EventSub)."""
    return {**redemption(redemption_id, reward_id), "status": "UNFULFILLED"}


async def create_reward_once(tmp_path: Path, api: FakeTwitchApi) -> str:
    """A first run creates the reward and remembers it; returns its id."""
    async with running_gateway(tmp_path, api):
        pass
    return next(iter(api.rewards))


async def test_redemption_is_not_handled_again_after_a_restart(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        api.queue.append(queued("r-1", reward_id))
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id))
        await wait_for(lambda: triggered)
    # Stopped before the game completed it: it is still in Twitch's queue.

    async with running_gateway(tmp_path, api) as (bus, _, triggered):
        assert triggered == [], "known redemptions are never triggered twice"
        await bus.publish(CompleteRedemption(redemption_id="r-1", outcome="fulfilled"))
        assert api.redemption_updates == [(reward_id, "r-1", "FULFILLED")]

        # A second completion (e.g. a refund after a crash) changes nothing.
        await bus.publish(CompleteRedemption(redemption_id="r-1", outcome="canceled"))
        assert len(api.redemption_updates) == 1


@pytest.mark.parametrize("policy", ["process", "refund", "ignore"])
async def test_missed_redemptions_follow_the_pending_setting(tmp_path: Path, policy: str):
    api = FakeTwitchApi()
    store_token(tmp_path)
    reward_id = await create_reward_once(tmp_path, api)
    api.queue.append(queued("r-9", reward_id))  # redeemed while the game was down

    async with running_gateway(tmp_path, api, pending_redemptions=policy) as (_, _, triggered):
        match policy:
            case "process":
                await wait_for(lambda: triggered)  # sent on its own once claimed
                [event] = triggered
                assert (event.redemption_id, event.action) == ("r-9", "looter.open_chest")
                assert event.args == {"chest": "wooden"}
                assert event.viewer.login == "alice"
            case "refund":
                assert triggered == []
                assert api.redemption_updates == [(reward_id, "r-9", "CANCELED")]
            case _:
                assert triggered == []
                assert api.redemption_updates == []
                assert [r["id"] for r in api.queue] == ["r-9"]


async def test_outcome_sent_while_offline_is_sent_after_reconnecting(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, eventsub, triggered):
        reward_id = next(iter(api.rewards))
        await eventsub.notify(REDEMPTION_ADDED, redemption("r-1", reward_id))
        await wait_for(lambda: triggered)

        api.offline = True
        await bus.publish(CompleteRedemption(redemption_id="r-1", outcome="fulfilled"))
        assert api.redemption_updates == []

        api.offline = False
        await eventsub.clients[0].close()  # the outage also dropped EventSub
        await wait_for(lambda: api.redemption_updates == [(reward_id, "r-1", "FULFILLED")])


async def test_retries_sign_in_until_twitch_is_reachable(tmp_path: Path):
    api = FakeTwitchApi()
    api.offline = True
    store_token(tmp_path)
    bus = InMemoryBus()
    states: list[ConnectionStateChanged] = []

    async def record(event: ConnectionStateChanged) -> None:
        states.append(event)

    bus.subscribe(ConnectionStateChanged, record)
    async with eventsub_server() as eventsub:
        gateway = TwitchGateway(bus, settings(tmp_path, eventsub.url), transport=api.transport)
        supervisor = Supervisor(bus)
        supervisor.add(gateway)
        await supervisor.start_all()
        try:
            await wait_for(lambda: len(states) >= 2)
            assert supervisor.state("twitch") == "running"
            api.offline = False
            async with asyncio.timeout(HANG_GUARD):
                await gateway.listening.wait()
        finally:
            await supervisor.stop_all()

    assert {s.state for s in states[:-1]} == {"disconnected"}
    assert "can't sign in" in (states[0].detail or "")
    assert states[-1].state == "connected"


SUBSCRIBE = "/helix/eventsub/subscriptions"


@pytest.mark.parametrize(
    "failures", [[503, 503], [503], [0, 503], [429]], ids=["all", "first", "second", "rate limit"]
)
async def test_temporary_subscribe_errors_are_retried(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, failures: list[int]
):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        api.subscriptions.clear()
        api.failures[SUBSCRIBE] = failures
        await eventsub.clients[0].close()

        def subscribed_to_both() -> bool:
            sessions = [s["transport"]["session_id"] for s in api.subscriptions]
            return any(sessions.count(session) == 2 for session in sessions)

        await wait_for(lambda: subscribed_to_both() and len(eventsub.clients) == 1)
        # The fake sends no keepalives, so a gateway that went on without one subscription
        # would reconnect too, only later: check that it never settled for less.
        assert "won't work" not in caplog.text
        await eventsub.notify(CHAT_MESSAGE, chat_message("!inventory"))
        await wait_for(lambda: triggered)


async def test_temporary_token_refresh_errors_are_retried(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (_, eventsub, triggered):
        api.subscriptions.clear()
        api.valid_tokens.discard("good")  # expires during the outage
        api.failures["/oauth2/token"] = [503, 429]
        await eventsub.clients[0].close()
        await wait_for(lambda: len(api.subscriptions) == 2 and len(eventsub.clients) == 1)
        assert api.failures["/oauth2/token"] == []
        await eventsub.notify(CHAT_MESSAGE, chat_message("!inventory"))
        await wait_for(lambda: triggered)


@pytest.mark.parametrize("failures", [[503, 503], [0, 503]], ids=["reading", "changing"])
async def test_a_failed_reward_sync_is_retried(tmp_path: Path, failures: list[int]):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, eventsub, _):
        await bus.publish(NOTHING)
        api.failures["/helix/channel_points/custom_rewards"] = failures
        await bus.publish(LOBBY)
        assert api.enabled_titles() == []
        await wait_for(lambda: api.enabled_titles() == ["Open chest"])
        assert eventsub.sessions == 1, "no reconnect needed"


async def test_a_reward_sync_retry_uses_the_latest_scenario(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with running_gateway(tmp_path, api) as (bus, _, _):
        api.failures["/helix/channel_points/custom_rewards"] = [503]
        await bus.publish(NOTHING)
        assert api.enabled_titles() == ["Open chest"]
        await bus.publish(LOBBY)  # back before the retry
        await asyncio.sleep(0.3)  # longer than the retry's wait
        assert api.enabled_titles() == ["Open chest"]


async def test_a_refused_token_refresh_ends_the_service(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with eventsub_server() as eventsub:
        gateway = TwitchGateway(
            InMemoryBus(), settings(tmp_path, eventsub.url), transport=api.transport
        )
        run = asyncio.create_task(gateway.run())
        async with asyncio.timeout(HANG_GUARD):
            await gateway.listening.wait()
            api.valid_tokens.clear()
            api.refresh_tokens.clear()  # the streamer disconnected the app
            await eventsub.clients[0].close()
            with pytest.raises(TwitchAuthError, match="refused to renew"):
                await run


# --- Authentication ----------------------------------------------------------------


async def sign_in(tmp_path: Path, api: FakeTwitchApi) -> tuple[TwitchUser, TwitchAuth]:
    async with httpx2.AsyncClient(transport=api.transport) as http:
        auth = TwitchAuth(http, settings(tmp_path))
        return await auth.sign_in(), auth


async def test_uses_stored_token_without_logging_in(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    user, _ = await sign_in(tmp_path, api)
    assert user.user_id == BROADCASTER
    assert "POST /oauth2/device" not in api.calls


async def test_expired_token_is_refreshed_and_saved(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path, access="expired")
    user, auth = await sign_in(tmp_path, api)
    assert user.login == "streamer"
    assert auth.access_token == "refreshed"
    saved = TokenStore(tmp_path / "token.json").load()
    assert saved is not None
    assert saved.access_token == "refreshed"
    assert saved.refresh_token != "refresh-1", "refresh tokens are single-use"


async def test_without_token_runs_device_code_flow(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    api = FakeTwitchApi()
    with caplog.at_level(logging.WARNING):
        user, auth = await sign_in(tmp_path, api)
    assert user.user_id == BROADCASTER
    assert auth.access_token == "refreshed"  # renewed right after the login
    assert "ABCD1234" in caplog.text
    assert (tmp_path / "token.json").is_file()


async def test_temporary_errors_do_not_end_the_device_login(tmp_path: Path):
    api = FakeTwitchApi()
    api.failures["/oauth2/token"] = [503]
    _, auth = await sign_in(tmp_path, api)
    assert auth.access_token == "refreshed"  # renewed right after the login
    assert api.calls.count("POST /oauth2/device") == 1, "the code stays the same"


async def test_device_code_is_reported_to_the_callback(tmp_path: Path):
    api = FakeTwitchApi()
    prompts: list[tuple[str, str]] = []

    async def login_needed(url: str, code: str) -> None:
        prompts.append((url, code))

    async with httpx2.AsyncClient(transport=api.transport) as http:
        await TwitchAuth(http, settings(tmp_path), on_login_needed=login_needed).sign_in()

    assert [code for _, code in prompts] == ["ABCD1234"]


async def test_unusable_refresh_token_falls_back_to_device_flow(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path, access="expired", refresh="revoked")
    _, auth = await sign_in(tmp_path, api)
    assert auth.access_token == "refreshed"  # renewed right after the login


async def test_token_missing_scopes_logs_in_again(tmp_path: Path):
    api = FakeTwitchApi()
    TokenStore(tmp_path / "token.json").save(
        Token(access_token="good", refresh_token="refresh-1", scopes=("user:read:chat",))
    )
    _, auth = await sign_in(tmp_path, api)
    assert auth.access_token == "refreshed"  # renewed right after the login


async def test_helix_refreshes_once_on_401(tmp_path: Path):
    api = FakeTwitchApi()
    store_token(tmp_path)
    async with httpx2.AsyncClient(transport=api.transport) as http:
        auth = TwitchAuth(http, settings(tmp_path))
        await auth.sign_in()
        api.valid_tokens.discard("good")  # the token expires while running
        helix = Helix(http, auth, "https://api.test/helix")

        assert await helix.get_manageable_rewards(BROADCASTER) == []
        assert auth.access_token == "refreshed"


async def test_a_confidential_application_is_reported_right_after_the_login(tmp_path: Path):
    api = FakeTwitchApi()
    api.confidential = True
    with pytest.raises(TwitchAuthError, match="wrong client type"):
        await sign_in(tmp_path, api)
    assert TokenStore(tmp_path / "token.json").load() is None, "it asks again next time"


async def test_a_wrong_client_id_is_explained(tmp_path: Path):
    api = FakeTwitchApi()
    api.unknown_client = True
    with pytest.raises(TwitchAuthError, match="doesn't know this client ID"):
        await sign_in(tmp_path, api)


async def test_the_login_of_another_application_is_not_used(tmp_path: Path):
    api = FakeTwitchApi()
    api.token_client_id = "another"  # the stored token was made before client_id changed
    store_token(tmp_path, refresh="belongs-to-another-app")
    with pytest.raises(TwitchAuthError, match="rejected the token"):  # the fake never changes it
        await sign_in(tmp_path, api)
    assert "POST /oauth2/device" in api.calls


@pytest.mark.parametrize(("kind", "allowed"), [("partner", True), ("", False)])
async def test_tells_whether_the_channel_can_have_rewards(tmp_path: Path, kind: str, allowed: bool):
    api = FakeTwitchApi()
    api.broadcaster_type = kind
    store_token(tmp_path)
    announced: list[bool | None] = []

    async def record(event: BroadcasterIdentified) -> None:
        announced.append(event.channel_points)

    async with running_gateway(tmp_path, api) as (bus, _, _):
        bus.subscribe(BroadcasterIdentified, record)
        await bus.publish(BroadcasterRequested())
        await wait_for(lambda: announced)
    assert announced == [allowed]


async def test_works_without_the_channel_details(tmp_path: Path):
    api = FakeTwitchApi()
    api.failures["/helix/users"] = [500]
    store_token(tmp_path)
    async with running_gateway(tmp_path, api):
        assert api.enabled_titles() == ["Open chest"]


def test_client_id_is_required_when_enabled():
    with pytest.raises(ValidationError, match="client_id is required"):
        TwitchSettings(enabled=True, client_id=None)
    assert TwitchSettings().enabled is False


async def test_ledger_remembers_reward_args_across_restarts(tmp_path: Path):
    """Needed for redemptions of rewards that are disabled by the time we catch up."""
    path = tmp_path / "twitch.sqlite3"
    ledger = Ledger(path)
    await ledger.remember_reward("rw-1", RewardTarget("cards.open_pack", {"pack": "starter"}))
    await ledger.remember_reward("rw-2", RewardTarget("looter.open_chest"))
    await ledger.close()

    reopened = Ledger(path)
    try:
        assert await reopened.reward_targets() == {
            "rw-1": RewardTarget("cards.open_pack", {"pack": "starter"}),
            "rw-2": RewardTarget("looter.open_chest", {}),
        }
    finally:
        await reopened.close()
