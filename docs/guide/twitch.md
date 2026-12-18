# Twitch

The Twitch gateway connects the game to your channel:

- **Channel point rewards.** For every action that has a `channel_points` trigger, the gateway creates a reward on your channel. A reward is enabled only while its [scenario](configuration.md#scenariostoml) is active; the rest of the time it is disabled (hidden from viewers), never deleted.
- **Redemptions.** When a viewer redeems one of these rewards, the matching action runs. The action then marks the redemption *fulfilled*, or *canceled*, which refunds the points.
- **Chat commands.** A chat message like `!inventory` runs the action with a `chat_command` trigger `inventory`, if the active scenario offers it.
- **Chat messages.** Actions can write to chat. Messages are sent as your (the broadcaster's) account.

Channel point rewards need an **Affiliate or Partner** channel. Chat commands work on any channel.

## 1. Register a Twitch application (once)

1. Go to the [Twitch developer console](https://dev.twitch.tv/console/apps) and log in. Two-factor authentication must be enabled on the account.
2. **Register Your Application**:
   - **Name**: anything unique, e.g. `yourname-stream-game`.
   - **OAuth Redirect URLs**: `http://localhost`. It isn't used, but the field is required.
   - **Category**: *Application Integration*.
   - **Client Type**: **Public**. This matters: the login flow used here works without a client secret only for public clients.
3. Open the application (**Manage**) and copy the **Client ID**.

## 2. Configure

Create `config/twitch.local.toml` (git-ignored):

```toml
enabled = true
client_id = "paste the client ID here"
```

The client ID isn't a secret, but it belongs to your Twitch app, which is why it goes in the local file. All settings are listed in [Configuration](configuration.md#twitchtoml).

## 3. Log in (once)

Start the system (`uv run tgame` or `tgame dev`). The first time, the [manager UI](manager.md) shows a banner *Twitch login needed: confirm the code ABCD1234* with an **Open** link, and the log shows:

```
WARNING tg_twitch_gateway.auth: Twitch login needed: open https://www.twitch.tv/activate?device-code=ABCD1234 and confirm the code ABCD1234 (log in as the broadcaster)
```

Open the link, log in **with your broadcaster account** and allow access. The gateway notices within a few seconds, and the banner disappears:

```
INFO    tg_twitch_gateway.auth: Twitch login confirmed
INFO    tg_twitch_gateway.service: Signed in to Twitch as yourname
INFO    tg_twitch_gateway.service: Created reward 'Open chest' for looter.open_chest (id 6f0c...)
INFO    tg_twitch_gateway.service: Listening on Twitch for redemptions and chat commands
```

The login is saved in `data/twitch-token.json` and renewed automatically, so you won't be asked again. **Treat this file like a password**: it gives access to your channel's rewards and chat. `data/` is git-ignored. Delete the file to log in again, e.g. with another account.

The app asks for these permissions:

| Scope | Used for |
|-------|----------|
| `channel:read:redemptions` | Receiving redemptions |
| `channel:manage:redemptions` | Creating, enabling and disabling rewards; fulfilling and refunding redemptions |
| `user:read:chat` | Receiving chat messages |
| `user:write:chat` | Writing to chat |

## How rewards are managed

- The gateway only touches rewards **it created itself**. Twitch enforces this: an app may only change rewards made with its own client ID. Your other rewards are left alone.
- Rewards are matched to triggers by **title**, ignoring capitalization. If you change a reward's cost or prompt in the config, the existing reward is updated on the next scenario change or restart. If you change its title, a new reward is created and the old one stays disabled. Delete it in the Twitch dashboard if you don't need it anymore.
- Change rewards **only in the config**, not in the Twitch dashboard. The gateway overwrites dashboard changes with the config values.
- When the system stops, all of its rewards are disabled, so nobody can redeem them while the game isn't running.
- Redemptions wait in your reward queue until the action marks them fulfilled or canceled. If the game crashes in between, you can refund them by hand in the Twitch reward queue.

## Testing without the real channel: Twitch CLI

The [Twitch CLI](https://dev.twitch.tv/docs/cli/) can run a mock EventSub server and send fake events. You still log in with your real account, and rewards are still created on your real channel. Only the *incoming events* come from the CLI.

1. Install it: `winget install Twitch.TwitchCLI` (or `scoop install twitch-cli`), see the [install guide](https://dev.twitch.tv/docs/cli/#installation).
2. Start the mock server in its own terminal:

   ```powershell
   twitch event websocket start-server
   ```

   It listens on `ws://127.0.0.1:8080/ws`.
3. Point the gateway at it, in `config/twitch.local.toml`:

   ```toml
   eventsub_url = "ws://127.0.0.1:8080/ws"
   eventsub_subscriptions_url = "http://127.0.0.1:8080/eventsub/subscriptions"
   ```

4. Start `uv run tgame dev` and wait for `Listening on Twitch for redemptions`. The mock server may not support chat events. In that case you also get `Can't subscribe to channel.chat.message, chat commands won't work`, which is fine here: redemptions still arrive. Test chat commands on the real channel. Note the reward id from the `Created reward ...` or `Enabled reward ...` line.
5. Send a fake redemption. `--item-id` sets the reward id; only redemptions of the game's own rewards are handled:

   ```powershell
   twitch event trigger channel.channel_points_custom_reward_redemption.add --transport=websocket --item-id <reward id>
   ```

   The action runs, the overlay plays its cue, and the log shows an error when the gateway tries to mark the fake redemption as fulfilled. That's expected: the real Twitch API doesn't know the fake redemption.

Remove the two `eventsub_*` lines again to go back to the real channel.

## Troubleshooting

| Log message | Cause and fix |
|-------------|---------------|
| `client_id is required when Twitch is enabled` | Add `client_id` to `config/twitch.local.toml` |
| `Twitch refused to start the login (invalid client)` | Wrong `client_id`, or the app's client type isn't *Public* |
| `Twitch login failed: ...` | The login wasn't confirmed in time (about 30 minutes) or was declined. Start the `twitch` service again in the [manager UI](manager.md) to get a new code |
| `Twitch refused to renew the login` / `The Twitch login was revoked` | You disconnected the app on Twitch, or changed your password. Start the `twitch` service again in the manager UI to log in again |
| `Can't read channel point rewards (403 ...)` | Channel points need an Affiliate or Partner channel |
| `... wasn't created by this app` | A reward with the same title already exists, created by hand or by another app. Rename or delete it, or change the `title` in the config |
| `Can't subscribe to <type>, ... won't work` | Twitch (or the mock server) rejected one event type. The rest keeps working. On the real channel, a missing permission is the usual cause: delete `data/twitch-token.json` and log in again |
| `EventSub connection lost ...; reconnecting` | Network problem. The gateway retries every `reconnect_seconds` and subscribes again |
| `Unknown redemption ...` | The game restarted between redemption and fulfilment. Refund the redemption by hand in the Twitch reward queue |

## Turning it off

Set `enabled = false` (or remove the line from `config/twitch.local.toml`). The game runs as before, and you can trigger actions from the [dev console](cli.md#tgame-dev). Rewards stay on Twitch, disabled.
