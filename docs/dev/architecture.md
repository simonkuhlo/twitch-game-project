# Architecture

The *why* behind these choices is in the [decision log](../mvp-plan.md#decision-log). This page describes how the system works today.

## Packages and allowed dependencies

```
features/looter ──────┐
                      ▼
services/game ────► packages/runtime ──► packages/contracts
services/overlay ─────┘ ▲ ▲
services/obs_gateway ───┘ │
services/manager ─────────┘  (+ imports the services above)
```

| Package | Import name | Role |
|---------|-------------|------|
| `packages/contracts` | `tg_contracts` | Message types. No logic |
| `packages/runtime` | `tg_runtime` | Bus, service lifecycle, settings loading, feature API |
| `services/game` | `tg_game` | Game host: sets up features, tracks the active scenario, routes actions |
| `services/obs_gateway` | `tg_obs_gateway` | Reads scene changes from OBS |
| `services/overlay` | `tg_overlay` | Web server for the OBS overlay |
| `services/manager` | `tg_manager` | Composition root and the `tgame` command |
| `features/<key>` | `tg_feature_<key>` | One feature each |

Rules (also in [CLAUDE.md](../../CLAUDE.md)):

- Services and features import only `tg_runtime` and `tg_contracts`. They never import each other, not even in tests.
- Only `tg_manager` imports services, because it wires them together. It never imports features; it discovers them.
- `packages/` and `services/` never mention a specific feature.

The repository is a **uv workspace**: every folder with a `pyproject.toml` under `packages/`, `services/` and `features/` is its own installable package. They share one lock file (`uv.lock`) and one virtual environment (`.venv`). The root `pyproject.toml` depends on `tg-manager` and on every feature, which is what makes `uv sync` install them.

## Messages and the bus

Components communicate only by publishing messages on the **bus** (`tg_runtime.bus`).

- **Messages** are immutable Pydantic models deriving from `Event` (something happened, past tense) or `Command` (please do something, imperative). Each gets a `message_id` (UUID) and a `created_at` timestamp (UTC).
- **`bus.publish(message)`** delivers the message to every handler subscribed to its class **or any base class**, and waits until all of them have finished. Handlers run concurrently. A handler that raises is logged and doesn't affect the publisher or other handlers.
- **`bus.subscribe(MessageType, handler)`** returns a `Subscription`; `subscription.cancel()` ends it.
- **Commands have exactly one handler.** A second subscription to the same concrete command type raises `DuplicateCommandHandlerError`, and publishing a command nobody handles logs a warning. To *observe* commands without handling them (e.g. in tests or an event log), subscribe to the `Command` base class.

The only implementation is `InMemoryBus`: everything runs in one process. Code depends on the `EventBus` protocol, so a networked bus could be added later without changing any service.

### Message catalogue

| Message | Kind | Published by | Handled by | Purpose |
|---------|------|--------------|------------|---------|
| `ActionTriggered` | Event | dev console (later: Twitch gateway) | game host | A viewer triggered `action` (e.g. `looter.open_chest`). Carries `viewer`, `source`, optional `user_input` and `redemption_id` |
| `SceneChanged` | Event | OBS gateway, dev console (`scene`) | game host | The live scene is now `scene`. Also published when only *reporting* the current scene |
| `CurrentSceneRequested` | Event | game host (on start) | OBS gateway | "Tell me the current scene"; answered with `SceneChanged` if OBS is connected |
| `ScenarioChanged` | Event | game host | *(Twitch gateway, M3)* | The active `scenario` (or `None`), its available `actions`, and the `bindings` (action + trigger) platforms should offer now. Gateways enable exactly these and disable everything else |
| `CurrentScenarioRequested` | Event | *(Twitch gateway, M3)* | game host | "Tell me the active scenario"; answered with `ScenarioChanged` |
| `PlayCue` | Command | features | overlay | Show cue `cue` (e.g. `looter.item_found`) with `data` |
| `CompleteRedemption` | Command | features | *(Twitch gateway, M3)* | Fulfill or cancel (refund) a channel point redemption |
| `SendChatMessage` | Command | *(features, M4)* | *(Twitch gateway, M3)* | Write to chat |
| `ServiceStateChanged` | Event | supervisor | *(manager UI, M5)* | A service is now `running`, `stopping`, `stopped` or `failed` |

The `...Requested` events exist because services start one after another: whoever starts later asks for the current state instead of relying on having seen the last change. This way the start order doesn't matter.

Supporting types: `Viewer` (`id`, `login`, `display_name`), the trigger specs `ChannelPointTrigger` and `ChatCommandTrigger` (union type `TriggerSpec`, see [configuration](../guide/configuration.md#actionsaction)), and `ActionTriggerBinding` (an action key plus a trigger).

## Services and their lifecycle

A service is any object with a `name` and an `async def run()` (`tg_runtime.Service` protocol):

```python
class MyService:
    name = "my-service"

    async def run(self) -> None:
        subscription = self._bus.subscribe(SomeEvent, self._on_event)  # setup
        try:
            await run_forever()  # or: a long-running loop / server
        finally:
            subscription.cancel()  # cleanup, always runs
```

The `Supervisor` runs each service's `run()` as an **asyncio task**:

| Method | Effect |
|--------|--------|
| `add(service)` | Register (names must be unique) |
| `start(name)` / `start_all()` | Create the task. State → `running`. No-op if already running |
| `stop(name)` / `stop_all()` | Cancel the task and wait for its cleanup. State → `stopping` → `stopped`. `stop_all` goes in reverse order |
| `state(name)` | `stopped`, `running`, `stopping` or `failed` |

Cancelling a task raises `CancelledError` at whatever the service is currently `await`ing, which is why cleanup goes in `finally`. If `run()` raises, the service becomes `failed`, and the error is logged and published in `ServiceStateChanged`. Other services are unaffected, and a failed service can be started again. If `run()` returns on its own, the service becomes `stopped`.

### Game host (`tg_game.GameHost`, name `game`)

It gets the enabled features and a `ScenarioTable` (built from `scenarios.toml` by the manager, see `tg_game.scenarios`). On start:

1. For each enabled feature, in `app.toml` order, it creates a `FeatureContext` and calls the feature's `setup(ctx)`.
2. It checks that every enabled action has a handler, and fails startup otherwise.
3. It subscribes to `ActionTriggered`, `SceneChanged` and `CurrentScenarioRequested`.
4. It activates the fallback scenario (or none), publishes `ScenarioChanged`, then publishes `CurrentSceneRequested`.

While running:

- **`SceneChanged`**: it looks up the scenario for the scene (or the fallback). If that differs from the active one, it switches and publishes `ScenarioChanged`.
- **`ActionTriggered`**: unknown and disabled actions are logged and ignored. Actions the active scenario doesn't offer are ignored too, and a channel point redemption is refunded with `CompleteRedemption(outcome="canceled")`. Otherwise the feature's handler runs.
- **`CurrentScenarioRequested`**: it republishes `ScenarioChanged`.

`GameHost.scenario` exposes the active scenario (used by the dev console's `status`). On stop, the host cancels its subscriptions and all subscriptions features made through their context.

**`ScenarioTable`** is built once at startup. It expands action patterns with `fnmatch` against the enabled action keys, keeping config order and dropping duplicates. It rejects a scene listed in two scenarios and an undefined fallback (`ConfigError`), and warns about patterns that match nothing. `for_scene(scene)` returns the scenario for an exact scene name, otherwise the fallback.

### OBS gateway (`tg_obs_gateway.ObsGateway`, name `obs`)

Added only if `obs.toml` has `enabled = true`.

- `protocol.py` is a minimal **obs-websocket v5** client built on the `websockets` library, with no OBS-specific dependency. Messages are JSON `{"op": <opcode>, "d": {...}}`. The handshake goes: server *Hello* (op 0, with an auth challenge if a password is set), then client *Identify* (op 1: RPC version, `eventSubscriptions` bit flags, auth response), then server *Identified* (op 2). The auth response is `base64(sha256(base64(sha256(password + salt)) + challenge))`, so the password itself is never sent. A wrong password makes OBS close the connection with code 4009.
- The gateway subscribes only to the *Scenes* event category (`1 << 2`). It reacts to the `CurrentProgramSceneChanged` event (op 5). After connecting, and on every `CurrentSceneRequested`, it sends a `GetCurrentProgramScene` request (op 6) and reports the answer (op 7). Both become `SceneChanged`.
- `run()` loops: connect, run the session, and on connection errors wait `reconnect_seconds` and retry, logging once per outage. Authentication problems (`ObsAuthError`) are not retried; they fail the service.
- The `connected` event is set while a session is established.
- Protocol reference: [obs-websocket protocol.md](https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md).

### Overlay (`tg_overlay.OverlayService`, name `overlay`)

- Runs a FastAPI app on uvicorn inside the same event loop. It binds the port itself, so a port that is already taken makes only this service fail, instead of uvicorn exiting the whole process.
- Handles `PlayCue`. A `CueResolver` maps the cue key to the feature's `[cues.*]` config, producing a `CueMessage` (`cue`, `template_url`, `assets_url`, `duration_ms`, `data`). A `Broadcaster` sends it as JSON to every connected page.
- Routes: `/` (page), `/static/*` (page scripts and styles from `tg_overlay/web/`), `/ws` (WebSocket), `/assets/<feature>/<path>`. An `AssetResolver` checks the override folder first, then the feature's `assets/`, and refuses paths that leave those folders.
- The page logic is in `tg_overlay/web/overlay.js`; see [Overlay](../guide/overlay.md) for template rules.
- `bound_port` and the `listening` event expose the actual port. Tests use `port = 0` to get any free port.

## Configuration loading

`tg_runtime.ConfigStore(config_dir)` reads *sections*: `load("overlay", OverlaySettings)` merges defaults, then `config/overlay.toml`, then `config/overlay.local.toml`, then `TGAME_OVERLAY__*` variables, and validates the result with the model. Validation errors become a `ConfigError` with a readable message. Details for users are in [Configuration](../guide/configuration.md).

Feature configuration (`tg_runtime.features`):

1. `FeatureDefinition.load(store)` reads the feature's `defaults.toml` and layers `config/features/<key>.toml` and `TGAME_FEATURES__<KEY>__*` on top.
2. The result is validated as a generic `FeatureConfig` (`settings` dict, `actions: dict[str, ActionConfig]`, `cues: dict[str, CueConfig]`).
3. `settings` is then validated with the feature's own `settings_model`.
4. The result is a `LoadedFeature`.

## Startup sequence (`tgame run`)

1. `tg_manager.build_system(config_dir)`:
   1. Load `app.toml` (`AppSettings`).
   2. `discover_features()` finds all installed features through the `tgame.features` entry point group.
   3. `load_features()` loads the enabled ones in order. An enabled but uninstalled feature is a `ConfigError`.
   4. Build the `ScenarioTable` from `scenarios.toml` and the enabled actions.
   5. Create the `InMemoryBus` and `Supervisor`, and add `GameHost`, `OverlayService` (with `overlay.toml` settings) and, if enabled, `ObsGateway` (with `obs.toml` settings), in that order.
2. Any `ConfigError` so far: print it, exit code 2.
3. `asyncio.run(...)`: `supervisor.start_all()`, then wait forever (or run the dev console).
4. Ctrl+C or `quit`: `supervisor.stop_all()`.

## Testing

- `uv run pytest` runs all tests under `packages/`, `services/` and `features/`. Each package keeps its tests in its own `tests/` folder.
- Async tests are plain `async def test_...` functions (pytest-asyncio in auto mode).
- `test_service.py` in the overlay starts the real uvicorn server, because FastAPI's `TestClient` bypasses uvicorn and would miss server-level problems.
- `services/manager/tests/test_docs.py` checks that the documentation covers all settings and features.
