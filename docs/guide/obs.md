# OBS

The system uses OBS in two ways:

1. **It reads the current scene** to decide which [scenario](configuration.md#scenariostoml) is active. This needs obs-websocket, which is built into OBS 28 and newer.
2. **OBS shows the overlay** as a Browser Source; see [Getting started](getting-started.md#add-the-overlay-to-obs). Features can have [overlays of their own](overlay.md#feature-overlays), each a source of its own.

While it runs, the system only listens: it doesn't switch scenes or touch sources. The only thing it can change in OBS is adding the overlay to a scene, and only when you click **Add to OBS** on the setup page.

**The easy way:** the manager's [guided setup](manager.md#guided-setup) connects OBS, lets you pick the scenes and adds the overlay. The rest of this page describes the same by hand.

## Set up obs-websocket

1. In OBS: **Tools → WebSocket Server Settings**.
2. Check **Enable WebSocket server**.
3. **Server Port**: keep `4455`, or put the port you choose into [`config/obs.toml`](configuration.md#obstoml).
4. **Enable Authentication**: recommended. Click **Show Connect Info** to see the password.
5. Create `config/obs.local.toml` with the password:

   ```toml
   password = "paste the password here"
   ```

   `*.local.toml` files are git-ignored, so the password doesn't end up in the repository.

## Map your scenes to scenarios

Open `config/scenarios.toml` and list your OBS scene names under the scenario they belong to. Names must match exactly, including capitalization and spaces:

```toml
[scenarios.lobby]
scenes = ["Just Chatting", "Starting Soon"]
actions = ["cards.*"]
```

Run `uv run tgame check` afterwards. It lists the scenarios.

## What you'll see

Starting with `tgame run` or `tgame dev`:

```
INFO    tg_obs_gateway.service: Connected to OBS at ws://127.0.0.1:4455
INFO    tg_obs_gateway.service: OBS scene: Just Chatting
INFO    tg_game.host: Scene 'Just Chatting' activates scenario 'lobby'
```

Every scene switch in OBS logs `OBS scene: ...`. If the new scene belongs to another scenario, it also logs `Scene ... activates scenario ...`.

The scene that counts is the **program** scene, the one that is live. In Studio Mode, changing the preview scene does nothing until you transition.

## OBS not running?

OBS and the game can be started in any order, and OBS can be closed and reopened while the game runs. While OBS isn't reachable, the gateway logs once:

```
WARNING tg_runtime.reconnect: Can't connect to OBS at ws://127.0.0.1:4455 (...); retrying with backoff up to 30s  service=obs target="OBS at ws://127.0.0.1:4455"
```

(`Lost connection to OBS ...` if it was connected before) and keeps retrying quietly: first after `reconnect_seconds`, then twice as long each time, up to `reconnect_max_seconds`. The [manager UI](manager.md#services-and-scenario) shows the connection under the `obs` service, with the time of the next attempt. Once OBS is up, the gateway connects, logs `Reconnected to OBS ... after 42s`, and reports the current scene. Until then the `fallback` scenario applies, if you configured one.

## Problems

| Log message | Cause and fix |
|-------------|---------------|
| `Can't connect to OBS ...` (while OBS is open) | WebSocket server not enabled, or wrong `host`/`port` |
| `Service obs failed` + `OBS requires a password` | Authentication is on in OBS: add `password` to `config/obs.local.toml` |
| `Service obs failed` + `OBS rejected the password` | Wrong password. Copy it again from *Show Connect Info* |
| Scene switches are logged, but no scenario changes | The scene name isn't listed in `scenarios.toml`, or is spelled differently there |

After a password failure the OBS connection stays off (the `obs` service shows *failed* in the [manager UI](manager.md)) until you start it again. Fix the password in `config/obs.local.toml` first, then **Restart** the system so it is read. Retrying with a wrong password would just fail again.

## Testing without OBS

Set `enabled = false` in `config/obs.toml`, or just don't start OBS. Then simulate scene switches in the [dev console](cli.md#tgame-dev):

```
> scene Just Chatting
Scenario 'lobby': cards.open_pack, cards.show_inventory, cards.show_loadout
```
