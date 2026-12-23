"""The Twitch gateway: channel point rewards, redemptions and chat commands.

It translates in both directions and contains no game logic:

- ``ScenarioChanged`` → rewards on Twitch: create or enable the rewards of the current
  bindings, disable all other rewards this app created. Chat commands are just remembered.
- EventSub notifications → ``ActionTriggered``: a redemption of one of our rewards, or a
  chat message starting with a configured command.
- ``CompleteRedemption`` / ``SendChatMessage`` → Helix API calls.

It knows actions only as opaque keys from the bindings; it has never heard of any feature.

Hardening: connection losses are retried with backoff (``ConnectionStateChanged`` tells the
manager). Every redemption goes through the :class:`~tg_twitch_gateway.ledger.Ledger`, so it
is handled once even if Twitch sends it twice or we restart halfway. After each (re)connect
the gateway sends outcomes Twitch hasn't confirmed and catches up on redemptions that
waited in the queue while it was away (``pending_redemptions``).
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
    BroadcasterIdentified,
    BroadcasterRequested,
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
from tg_runtime import Backoff, ConnectionMonitor, EventBus, log_context
from tg_twitch_gateway.auth import TwitchAuth, TwitchAuthError, TwitchUser, is_temporary
from tg_twitch_gateway.eventsub import EventSubClosed, Notification, run_session
from tg_twitch_gateway.helix import ChannelUser, Helix, Redemption, TwitchApiError
from tg_twitch_gateway.ledger import Ledger, LedgerEntry, Outcome, RewardTarget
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
REWARD_CHANNELS = {"affiliate", "partner"}
"""The ``broadcaster_type`` values that may have channel point rewards."""
SUBSCRIPTIONS = {REDEMPTION_ADDED: "redemptions", CHAT_MESSAGE: "chat commands"}
"""EventSub types we subscribe to (all version 1), and what depends on each."""
NETWORK_ERRORS = (
    OSError,
    EventSubClosed,
    ConnectionClosed,
    InvalidHandshake,
    InvalidURI,
    httpx2.TransportError,
)
"""Errors that a reconnect can cure."""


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
        self._channel: ChannelUser | None = None
        self._bindings: tuple[ActionTriggerBinding, ...] | None = None
        self._chat_commands: dict[str, RewardTarget] = {}  # command → action and args
        # reward id → action and args (also from the ledger, for rewards disabled meanwhile)
        self._reward_targets: dict[str, RewardTarget] = {}
        self._ledger: Ledger | None = None
        self._sync_lock = asyncio.Lock()
        self._sync_retry: asyncio.Task[None] | None = None
        self._catch_up_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()
        self._monitor = ConnectionMonitor(
            bus,
            self.name,
            "Twitch",
            Backoff(settings.reconnect_seconds, settings.reconnect_max_seconds),
        )
        self.listening = asyncio.Event()
        """Set while EventSub is connected and subscribed (used by tests)."""
        self.caught_up = asyncio.Event()
        """Set once a catch-up on owed outcomes and queued redemptions has finished, cleared
        while the next one runs (used by tests)."""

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
            self._bus.subscribe(BroadcasterRequested, self._on_broadcaster_requested),
        ]
        ledger = self._ledger = Ledger(self._settings.state_file)
        try:
            self._reward_targets = await ledger.reward_targets()
            forgotten = await ledger.forget_older_than(self._settings.redemption_history_days)
            if forgotten:
                logger.debug("Forgot %d old redemptions", forgotten)
            async with httpx2.AsyncClient(timeout=15, transport=self._transport) as http:
                auth = TwitchAuth(http, self._settings, on_login_needed=self._ask_for_login)
                self._user = await self._sign_in(auth)
                self._helix = Helix(http, auth, self._settings.api_url)
                logger.info("Signed in to Twitch as %s", self._user.login)
                self._channel = await self._read_channel(self._helix)
                try:
                    await self._announce_broadcaster()
                    await self._bus.publish(CurrentScenarioRequested())
                    await _until_first_exits(auth.keep_validating(), self._listen())
                finally:
                    await self._disable_rewards_on_exit()
        finally:
            for subscription in subscriptions:
                subscription.cancel()
            for task in self._tasks:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
            await ledger.close()
            self._ledger = None
            self._helix = None
            self._user = None
            self._channel = None
            self.listening.clear()
            self.caught_up.clear()

    async def _on_broadcaster_requested(self, _: BroadcasterRequested) -> None:
        if self._user is not None:
            await self._announce_broadcaster()

    async def _announce_broadcaster(self) -> None:
        user = self._user
        if user is None:
            return
        channel = self._channel
        name = user.login if channel is None else channel.display_name
        broadcaster = Viewer(id=user.user_id, login=user.login, display_name=name)
        rewards = None if channel is None else channel.broadcaster_type in REWARD_CHANNELS
        await self._bus.publish(
            BroadcasterIdentified(broadcaster=broadcaster, channel_points=rewards)
        )

    async def _read_channel(self, helix: Helix) -> ChannelUser | None:
        """The channel's name and type. Only informative, so an error doesn't stop anything."""
        try:
            return await helix.get_me()
        except (TwitchApiError, TwitchAuthError, httpx2.TransportError) as error:
            logger.warning("Can't read the channel's details: %s", error)
            return None

    async def _sign_in(self, auth: TwitchAuth) -> TwitchUser:
        """Sign in, retrying with backoff while Twitch can't be reached."""
        while True:
            try:
                try:
                    return await auth.sign_in()
                finally:
                    await self._bus.publish(OperatorPromptCleared(key=LOGIN_PROMPT))
            except (httpx2.TransportError, httpx2.HTTPStatusError) as error:
                if isinstance(error, httpx2.HTTPStatusError) and not is_temporary(
                    error.response.status_code
                ):
                    raise
                await self._monitor.failed(f"can't sign in: {error}")

    # --- EventSub: Twitch → bus ----------------------------------------------------

    async def _listen(self) -> None:
        while True:
            try:
                await run_session(
                    self._settings.eventsub_url, self._subscribe, self._on_notification
                )
                detail = "EventSub session ended"
            except TwitchApiError as error:
                if not error.temporary:
                    raise  # e.g. a missing permission: reconnecting won't help
                detail = str(error)
            except NETWORK_ERRORS as error:
                detail = str(error) or type(error).__name__
            finally:
                self.listening.clear()
            await self._monitor.failed(detail)  # waits before the next attempt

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
                if error.temporary:
                    raise  # reconnect and subscribe to everything again
                # One missing event type (e.g. the Twitch CLI mock server doesn't know
                # channel.chat.message) shouldn't take the other one down with it.
                logger.error("Can't subscribe to %s, %s won't work: %s", event_type, purpose, error)
            else:
                active.append(purpose)
        if not active:
            raise TwitchApiError(400, "Twitch accepted none of the EventSub subscriptions")
        # Rewards may be out of date (a scenario change while disconnected, or a failed sync).
        await self._sync_rewards()
        self.listening.set()
        logger.info("Listening on Twitch for %s", " and ".join(active))
        await self._monitor.connected()
        # In the background: the session must keep reading messages meanwhile.
        self._spawn(self._catch_up())

    async def _on_notification(self, notification: Notification) -> None:
        # Handle in the background: a slow game handler must not delay reading the socket,
        # or Twitch's keepalive deadline could pass.
        self._spawn(self._handle(notification))

    def _spawn(self, coroutine: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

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
        target = self._reward_targets.get(event.reward.id)
        if target is None:
            logger.debug("Ignoring redemption of reward %s: not one of ours", event.reward.id)
            return
        if event.status != "unfulfilled":
            return  # already handled (or the reward skips the queue)
        with log_context(redemption=event.id, action=target.action):
            if self._ledger is None or not await self._ledger.claim(event.id, event.reward.id):
                logger.debug("Redemption %s was already handled", event.id)
                return
            await self._trigger(event, target)

    async def _trigger(self, event: RedemptionEvent, target: RewardTarget) -> None:
        await self._bus.publish(
            ActionTriggered(
                action=target.action,
                viewer=Viewer(
                    id=event.user_id, login=event.user_login, display_name=event.user_name
                ),
                source="channel_points",
                user_input=event.user_input or None,
                redemption_id=event.id,
                args=target.args,
            )
        )

    async def _on_chat_message(self, event: ChatMessageEvent) -> None:
        text = event.message.text.strip()
        prefix = self._settings.command_prefix
        if not text.startswith(prefix):
            return
        command, _, rest = text.removeprefix(prefix).partition(" ")
        target = self._chat_commands.get(command.lower())
        if target is None:
            return
        await self._bus.publish(
            ActionTriggered(
                action=target.action,
                viewer=Viewer(
                    id=event.chatter_user_id,
                    login=event.chatter_user_login,
                    display_name=event.chatter_user_name,
                ),
                source="chat_command",
                user_input=rest.strip() or None,
                chat_message_id=event.message_id,
                args=target.args,
            )
        )

    # --- Bus → Twitch --------------------------------------------------------------

    async def _on_scenario_changed(self, event: ScenarioChanged) -> None:
        self._bindings = event.bindings
        commands: dict[str, RewardTarget] = {}
        for binding in event.bindings:
            if not isinstance(binding.trigger, ChatCommandTrigger):
                continue
            if binding.trigger.command in commands:
                logger.error(
                    "Two actions use the chat command %r; %s doesn't get it",
                    binding.trigger.command,
                    binding.action,
                )
                continue
            commands[binding.trigger.command] = RewardTarget(binding.action, binding.trigger.args)
        self._chat_commands = commands
        await self._sync_rewards()

    async def _sync_rewards(self) -> None:
        """Bring the rewards on Twitch in line with the bindings; if a temporary error gets in
        the way, keep trying in the background."""
        if await self._try_sync_rewards():
            self._cancel_sync_retry()
        elif self._sync_retry is None or self._sync_retry.done():
            self._sync_retry = self._spawn(self._retry_sync_rewards())

    async def _retry_sync_rewards(self) -> None:
        backoff = Backoff(self._settings.reconnect_seconds, self._settings.reconnect_max_seconds)
        try:
            while True:
                await asyncio.sleep(backoff.next_delay())
                if await self._try_sync_rewards():
                    logger.info("Channel point rewards are up to date again")
                    return
        except TwitchAuthError as error:
            logger.error("Can't sync rewards: %s", error)  # the validation ends the service

    def _cancel_sync_retry(self) -> None:
        if self._sync_retry is not None:
            self._sync_retry.cancel()
            self._sync_retry = None

    async def _try_sync_rewards(self) -> bool:
        """Sync once; ``False`` if a temporary error left something to do."""
        if self._helix is None or self._bindings is None:
            return True  # not signed in yet, or no scenario known yet: sync later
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
                if error.temporary:
                    logger.warning("Can't sync rewards now (%s); retrying", error)
                    return False
                logger.error("Can't read channel point rewards (%s)%s", error, _hint(error))
                return True
            except httpx2.TransportError as error:
                logger.warning("Can't reach Twitch to sync rewards (%s); retrying", error)
                return False

            complete = True
            for step in plan_sync(wanted, existing):
                try:
                    await self._apply(helix, user.user_id, step)
                except TwitchApiError as error:
                    if error.temporary:
                        logger.warning("Reward sync step %s failed (%s); retrying", step, error)
                        complete = False
                        continue
                    logger.error("Reward sync step %s failed: %s%s", step, error, _hint(error))
                except httpx2.TransportError as error:
                    logger.warning("Reward sync interrupted (%s); retrying", error)
                    return False
            return complete

    async def _apply(self, helix: Helix, broadcaster_id: str, step: Step) -> None:
        match step:
            case Create(action, trigger):
                reward = await helix.create_reward(broadcaster_id, reward_fields(trigger))
                await self._remember_reward(reward.id, RewardTarget(action, trigger.args))
                logger.info("Created reward %r for %s (id %s)", reward.title, action, reward.id)
            case Update(action, trigger, reward_id):
                reward = await helix.update_reward(
                    broadcaster_id, reward_id, reward_fields(trigger)
                )
                await self._remember_reward(reward.id, RewardTarget(action, trigger.args))
                logger.info("Enabled reward %r for %s (id %s)", reward.title, action, reward.id)
            case Keep(action, trigger, reward_id):
                await self._remember_reward(reward_id, RewardTarget(action, trigger.args))
            case Disable(reward):
                await helix.update_reward(broadcaster_id, reward.id, {"is_enabled": False})
                logger.info("Disabled reward %r", reward.title)

    async def _remember_reward(self, reward_id: str, target: RewardTarget) -> None:
        if self._reward_targets.get(reward_id) != target:
            self._reward_targets[reward_id] = target
            if self._ledger is not None:
                await self._ledger.remember_reward(reward_id, target)

    async def _disable_rewards_on_exit(self) -> None:
        """Best effort: rewards redeemed while the game isn't running would just pile up."""
        self._cancel_sync_retry()  # or it could enable them again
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

    # --- Completing redemptions and catching up ------------------------------------

    async def _on_complete_redemption(self, command: CompleteRedemption) -> None:
        with log_context(redemption=command.redemption_id):
            await self._complete(command.redemption_id, command.outcome)

    async def _complete(self, redemption_id: str, outcome: Outcome) -> None:
        if self._ledger is None:
            logger.warning("Twitch gateway not running: can't complete %s", redemption_id)
            return
        before = await self._ledger.owe(redemption_id, outcome)
        if before is None:
            logger.warning("Unknown redemption %s: not ours, or long forgotten", redemption_id)
            return
        if before.state in ("owed", "done"):
            # e.g. a handler completed it and then failed, and the host refunded it too
            logger.info(
                "Redemption %s is already %s; ignoring %s", redemption_id, before.outcome, outcome
            )
            return
        await self._send_outcome(LedgerEntry(redemption_id, before.reward_id, "owed", outcome))

    async def _send_outcome(self, entry: LedgerEntry) -> None:
        """Tell Twitch; on network trouble keep it owed, to retry after the next reconnect."""
        if self._helix is None or self._user is None or self._ledger is None:
            logger.warning("Not connected to Twitch: %s is sent later", entry.redemption_id)
            return
        status = "FULFILLED" if entry.outcome == "fulfilled" else "CANCELED"
        try:
            await self._helix.update_redemption(
                self._user.user_id, entry.reward_id, entry.redemption_id, status
            )
        except httpx2.TransportError as error:
            logger.warning("Can't reach Twitch (%s); %s is sent later", error, entry.redemption_id)
            return
        except TwitchApiError as error:
            if error.temporary:
                logger.warning("Twitch is busy (%s); %s is sent later", error, entry.redemption_id)
                return
            # e.g. someone fulfilled or refunded it by hand meanwhile: retrying won't help
            logger.error("Could not mark redemption %s %s: %s", entry.redemption_id, status, error)
        else:
            logger.info(
                "Redemption %s %s",
                entry.redemption_id,
                "fulfilled" if status == "FULFILLED" else "refunded",
            )
        await self._ledger.done(entry.redemption_id)

    async def _catch_up(self) -> None:
        """Send owed outcomes, then handle redemptions that waited in the queue meanwhile."""
        async with self._catch_up_lock:
            self.caught_up.clear()
            try:
                await self._catch_up_now()
            finally:
                self.caught_up.set()

    async def _catch_up_now(self) -> None:
        """The catch-up itself (see :meth:`_catch_up`)."""
        if self._helix is None or self._user is None or self._ledger is None:
            return
        helix, user, ledger = self._helix, self._user, self._ledger
        try:
            for entry in await ledger.owed():
                with log_context(redemption=entry.redemption_id):
                    await self._send_outcome(entry)
            ours = {reward.id for reward in await helix.get_manageable_rewards(user.user_id)}
            for reward_id, target in list(self._reward_targets.items()):
                if reward_id in ours:
                    for redemption in await helix.get_unfulfilled_redemptions(
                        user.user_id, reward_id
                    ):
                        with log_context(redemption=redemption.id, action=target.action):
                            await self._catch_up_on(redemption, target)
        except (TwitchApiError, httpx2.TransportError) as error:
            logger.warning("Catching up on redemptions failed (%s); retrying later", error)

    async def _catch_up_on(self, redemption: Redemption, target: RewardTarget) -> None:
        ledger = self._ledger
        if ledger is None or await ledger.get(redemption.id) is not None:
            return  # known: handled, being handled, or ignored before
        missed = f"Found redemption {redemption.id} from {redemption.redeemed_at} in the queue"
        match self._settings.pending_redemptions:
            case "process":
                if await ledger.claim(redemption.id, redemption.reward.id):
                    logger.info("%s: processing it", missed)
                    event = RedemptionEvent(
                        id=redemption.id,
                        user_id=redemption.user_id,
                        user_login=redemption.user_login,
                        user_name=redemption.user_name,
                        user_input=redemption.user_input,
                        status="unfulfilled",
                        reward=_Reward(id=redemption.reward.id),
                    )
                    self._spawn(self._trigger(event, target))
            case "refund":
                if await ledger.claim(redemption.id, redemption.reward.id):
                    logger.info("%s: refunding it", missed)
                    await self._complete(redemption.id, "canceled")
            case "ignore":
                if await ledger.claim(redemption.id, redemption.reward.id, state="ignored"):
                    logger.info("%s: leaving it there (pending_redemptions = ignore)", missed)

    async def _on_send_chat_message(self, command: SendChatMessage) -> None:
        if self._helix is None or self._user is None:
            logger.warning("Not signed in to Twitch: dropping chat message %r", command.text)
            return
        me = self._user.user_id
        try:
            await self._helix.send_chat_message(me, me, command.text, command.reply_to_message_id)
        except (TwitchApiError, httpx2.TransportError) as error:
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
