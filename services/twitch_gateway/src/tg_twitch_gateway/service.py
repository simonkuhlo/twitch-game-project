"""The Twitch gateway: channel point rewards, redemptions and chat commands.

It translates in both directions and contains no game logic:

- ``ScenarioChanged`` → rewards on Twitch: create or enable the rewards of the current
  bindings, disable all other rewards this app created. Chat commands are just remembered.
- EventSub notifications → ``ActionTriggered``: a redemption of one of our rewards, or a
  chat message starting with a configured command.
- ``CompleteRedemption`` / ``SendChatMessage`` → Helix API calls.

It knows actions only as opaque keys from the bindings; it has never heard of any feature.
"""

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

import httpx2
from pydantic import BaseModel
from websockets.exceptions import ConnectionClosed, InvalidHandshake, InvalidURI

from tg_contracts import (
    ActionTriggerBinding,
    ActionTriggered,
    ChannelPointTrigger,
    ChatCommandTrigger,
    CompleteRedemption,
    CurrentScenarioRequested,
    OperatorPromptCleared,
    OperatorPromptRaised,
    ScenarioChanged,
    SendChatMessage,
    Viewer,
)
from tg_runtime import EventBus
from tg_twitch_gateway.auth import TwitchAuth, TwitchUser
from tg_twitch_gateway.eventsub import EventSubClosed, Notification, run_session
from tg_twitch_gateway.helix import Helix, TwitchApiError
from tg_twitch_gateway.rewards import (
    Create,
    Disable,
    Keep,
    Step,
    Update,
    plan_sync,
    reward_fields,
)
from tg_twitch_gateway.settings import TwitchSettings

logger = logging.getLogger(__name__)

REDEMPTION_ADDED = "channel.channel_points_custom_reward_redemption.add"
CHAT_MESSAGE = "channel.chat.message"
LOGIN_PROMPT = "twitch.login"
SUBSCRIPTIONS = {REDEMPTION_ADDED: "redemptions", CHAT_MESSAGE: "chat commands"}
"""EventSub types we subscribe to (all version 1), and what depends on each."""


# --- Notification payloads (only the fields we use) ----------------------------


class _Reward(BaseModel):
    id: str


class RedemptionEvent(BaseModel):
    id: str
    user_id: str
    user_login: str
    user_name: str
    user_input: str = ""
    status: str
    reward: _Reward


class _ChatText(BaseModel):
    text: str


class ChatMessageEvent(BaseModel):
    message_id: str
    chatter_user_id: str
    chatter_user_login: str
    chatter_user_name: str
    message: _ChatText


# --- The service ---------------------------------------------------------------


class TwitchGateway:
    name = "twitch"

    def __init__(
        self,
        bus: EventBus,
        settings: TwitchSettings,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self._bus = bus
        self._settings = settings
        self._transport = transport  # tests replace the network with a fake
        self._helix: Helix | None = None
        self._user: TwitchUser | None = None
        self._bindings: tuple[ActionTriggerBinding, ...] | None = None
        self._chat_commands: dict[str, str] = {}  # command → action
        self._reward_actions: dict[str, str] = {}  # reward id → action
        self._redemptions: dict[str, str] = {}  # open redemption id → reward id
        self._sync_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._reported_unreachable = False
        self.listening = asyncio.Event()
        """Set while EventSub is connected and subscribed (used by tests and later the UI)."""

    async def _ask_for_login(self, url: str, code: str) -> None:
        await self._bus.publish(
            OperatorPromptRaised(
                key=LOGIN_PROMPT,
                service=self.name,
                text=f"Twitch login needed: confirm the code {code} (log in as the broadcaster)",
                url=url,
            )
        )

    async def run(self) -> None:
        subscriptions = [
            self._bus.subscribe(ScenarioChanged, self._on_scenario_changed),
            self._bus.subscribe(CompleteRedemption, self._on_complete_redemption),
            self._bus.subscribe(SendChatMessage, self._on_send_chat_message),
        ]
        try:
            async with httpx2.AsyncClient(timeout=15, transport=self._transport) as http:
                auth = TwitchAuth(http, self._settings, on_login_needed=self._ask_for_login)
                try:
                    self._user = await auth.sign_in()
                finally:
                    await self._bus.publish(OperatorPromptCleared(key=LOGIN_PROMPT))
                self._helix = Helix(http, auth, self._settings.api_url)
                logger.info("Signed in to Twitch as %s", self._user.login)
                try:
                    await self._sync_rewards()  # in case a scenario arrived during login
                    await self._bus.publish(CurrentScenarioRequested())
                    await _until_first_exits(auth.keep_validating(), self._listen())
                finally:
                    await self._disable_rewards_on_exit()
        finally:
            for subscription in subscriptions:
                subscription.cancel()
            for task in self._tasks:
                task.cancel()
            self._helix = None
            self._user = None
            self.listening.clear()

    # --- EventSub: Twitch → bus ----------------------------------------------------

    async def _listen(self) -> None:
        while True:
            try:
                await run_session(
                    self._settings.eventsub_url, self._subscribe, self._on_notification
                )
            except (OSError, EventSubClosed, ConnectionClosed, InvalidHandshake, InvalidURI) as e:
                if not self._reported_unreachable:
                    logger.warning(
                        "EventSub connection lost (%s); reconnecting every %gs",
                        e,
                        self._settings.reconnect_seconds,
                    )
                    self._reported_unreachable = True
            finally:
                self.listening.clear()
            await asyncio.sleep(self._settings.reconnect_seconds)

    async def _subscribe(self, session_id: str) -> None:
        helix, user = self._require()
        me = user.user_id
        conditions = {
            REDEMPTION_ADDED: {"broadcaster_user_id": me},
            CHAT_MESSAGE: {"broadcaster_user_id": me, "user_id": me},
        }
        active: list[str] = []
        for event_type, purpose in SUBSCRIPTIONS.items():
            try:
                await helix.subscribe(
                    self._settings.subscriptions_url,
                    session_id,
                    event_type,
                    "1",
                    conditions[event_type],
                )
            except TwitchApiError as error:
                # One missing event type (e.g. the Twitch CLI mock server doesn't know
                # channel.chat.message) shouldn't take the other one down with it.
                logger.error("Can't subscribe to %s, %s won't work: %s", event_type, purpose, error)
            else:
                active.append(purpose)
        if not active:
            raise TwitchApiError(400, "Twitch accepted none of the EventSub subscriptions")
        self._reported_unreachable = False
        self.listening.set()
        logger.info("Listening on Twitch for %s", " and ".join(active))

    async def _on_notification(self, notification: Notification) -> None:
        # Handle in the background: a slow game handler must not delay reading the socket,
        # or Twitch's keepalive deadline could pass.
        task = asyncio.create_task(self._handle(notification))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _handle(self, notification: Notification) -> None:
        try:
            if notification.type == REDEMPTION_ADDED:
                await self._on_redemption(RedemptionEvent.model_validate(notification.event))
            elif notification.type == CHAT_MESSAGE:
                await self._on_chat_message(ChatMessageEvent.model_validate(notification.event))
            else:
                logger.debug("Ignoring notification %s", notification.type)
        except Exception:
            logger.exception("Failed to handle %s", notification.type)

    async def _on_redemption(self, event: RedemptionEvent) -> None:
        action = self._reward_actions.get(event.reward.id)
        if action is None:
            logger.debug("Ignoring redemption of reward %s: not one of ours", event.reward.id)
            return
        if event.status != "unfulfilled":
            return  # already handled (or the reward skips the queue)
        self._redemptions[event.id] = event.reward.id
        await self._bus.publish(
            ActionTriggered(
                action=action,
                viewer=Viewer(
                    id=event.user_id, login=event.user_login, display_name=event.user_name
                ),
                source="channel_points",
                user_input=event.user_input or None,
                redemption_id=event.id,
            )
        )

    async def _on_chat_message(self, event: ChatMessageEvent) -> None:
        text = event.message.text.strip()
        prefix = self._settings.command_prefix
        if not text.startswith(prefix):
            return
        command, _, rest = text.removeprefix(prefix).partition(" ")
        action = self._chat_commands.get(command.lower())
        if action is None:
            return
        await self._bus.publish(
            ActionTriggered(
                action=action,
                viewer=Viewer(
                    id=event.chatter_user_id,
                    login=event.chatter_user_login,
                    display_name=event.chatter_user_name,
                ),
                source="chat_command",
                user_input=rest.strip() or None,
                chat_message_id=event.message_id,
            )
        )

    # --- Bus → Twitch --------------------------------------------------------------

    async def _on_scenario_changed(self, event: ScenarioChanged) -> None:
        self._bindings = event.bindings
        self._chat_commands = {
            binding.trigger.command: binding.action
            for binding in event.bindings
            if isinstance(binding.trigger, ChatCommandTrigger)
        }
        await self._sync_rewards()

    async def _sync_rewards(self) -> None:
        if self._helix is None or self._bindings is None:
            return  # not signed in yet, or no scenario known yet: sync later
        helix, user = self._require()
        async with self._sync_lock:
            wanted: list[tuple[str, ChannelPointTrigger]] = []
            for binding in self._bindings:
                trigger = binding.trigger
                if not isinstance(trigger, ChannelPointTrigger):
                    continue
                if any(t.title.casefold() == trigger.title.casefold() for _, t in wanted):
                    logger.error(
                        "Two actions use the reward title %r; %s doesn't get it",
                        trigger.title,
                        binding.action,
                    )
                    continue
                wanted.append((binding.action, trigger))

            try:
                existing = await helix.get_manageable_rewards(user.user_id)
            except TwitchApiError as error:
                logger.error("Can't read channel point rewards (%s)%s", error, _hint(error))
                return

            for step in plan_sync(wanted, existing):
                try:
                    await self._apply(helix, user.user_id, step)
                except TwitchApiError as error:
                    logger.error("Reward sync step %s failed: %s%s", step, error, _hint(error))

    async def _apply(self, helix: Helix, broadcaster_id: str, step: Step) -> None:
        match step:
            case Create(action, trigger):
                reward = await helix.create_reward(broadcaster_id, reward_fields(trigger))
                self._reward_actions[reward.id] = action
                logger.info("Created reward %r for %s (id %s)", reward.title, action, reward.id)
            case Update(action, trigger, reward_id):
                reward = await helix.update_reward(
                    broadcaster_id, reward_id, reward_fields(trigger)
                )
                self._reward_actions[reward.id] = action
                logger.info("Enabled reward %r for %s (id %s)", reward.title, action, reward.id)
            case Keep(action, reward_id):
                self._reward_actions[reward_id] = action
            case Disable(reward):
                await helix.update_reward(broadcaster_id, reward.id, {"is_enabled": False})
                logger.info("Disabled reward %r", reward.title)

    async def _disable_rewards_on_exit(self) -> None:
        """Best effort: rewards redeemed while the game isn't running would just pile up."""
        if self._helix is None or self._user is None:
            return
        try:
            async with asyncio.timeout(5):
                for reward in await self._helix.get_manageable_rewards(self._user.user_id):
                    if reward.is_enabled:
                        await self._helix.update_reward(
                            self._user.user_id, reward.id, {"is_enabled": False}
                        )
                        logger.info("Disabled reward %r", reward.title)
        except (TwitchApiError, httpx2.HTTPError, TimeoutError) as error:
            logger.warning("Could not disable rewards on shutdown: %s", error)

    async def _on_complete_redemption(self, command: CompleteRedemption) -> None:
        if self._helix is None or self._user is None:
            logger.warning("Not signed in to Twitch: can't complete %s", command.redemption_id)
            return
        reward_id = self._redemptions.pop(command.redemption_id, None)
        if reward_id is None:
            logger.warning("Unknown redemption %s (from before a restart?)", command.redemption_id)
            return
        status = "FULFILLED" if command.outcome == "fulfilled" else "CANCELED"
        try:
            await self._helix.update_redemption(
                self._user.user_id, reward_id, command.redemption_id, status
            )
        except TwitchApiError as error:
            logger.error(
                "Could not mark redemption %s %s: %s", command.redemption_id, status, error
            )
            return
        logger.info(
            "Redemption %s %s",
            command.redemption_id,
            "fulfilled" if status == "FULFILLED" else "refunded",
        )

    async def _on_send_chat_message(self, command: SendChatMessage) -> None:
        if self._helix is None or self._user is None:
            logger.warning("Not signed in to Twitch: dropping chat message %r", command.text)
            return
        me = self._user.user_id
        try:
            await self._helix.send_chat_message(me, me, command.text, command.reply_to_message_id)
        except TwitchApiError as error:
            logger.error("Could not send chat message: %s", error)

    def _require(self) -> tuple[Helix, TwitchUser]:
        if self._helix is None or self._user is None:
            raise RuntimeError("Not signed in to Twitch")
        return self._helix, self._user


def _hint(error: TwitchApiError) -> str:
    if error.status == 403:
        return " (channel points need an Affiliate or Partner channel)"
    if error.status == 400 and "DUPLICATE" in error.message.upper():
        return (
            " (a reward with this title exists but wasn't created by this app: "
            "rename or delete it in the Twitch dashboard)"
        )
    return ""


async def _until_first_exits(*coroutines: Coroutine[Any, Any, None]) -> None:
    """Run all concurrently; when one ends (or fails), cancel the others and re-raise."""
    tasks = [asyncio.create_task(c) for c in coroutines]
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
