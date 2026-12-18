# Architecture

The *why* behind these choices is in the [decision log](../mvp-plan.md#decision-log). This page describes how the system works today.

## Packages and allowed dependencies

```
features/looter ─────┐
                     ▼
services/game ──► packages/runtime ──► packages/contracts
services/overlay ────┘ ▲
services/manager ──────┘  (+ imports services/game and services/overlay)
```

| Package | Import name | Role |
|---------|-------------|------|
| `packages/contracts` | `tg_contracts` | Message types. No logic |
| `packages/runtime` | `tg_runtime` | Bus, service lifecycle, settings loading, feature API |
| `services/game` | `tg_game` | Game host: sets up features, routes actions |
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
| `PlayCue` | Command | features | overlay | Show cue `cue` (e.g. `looter.item_found`) with `data` |
| `CompleteRedemption` | Command | features | *(Twitch gateway, M3)* | Fulfill or cancel (refund) a channel point redemption |
| `SyncTriggers` | Command | *(game host, M2)* | *(Twitch gateway, M3)* | Make exactly these triggers available on Twitch |
| `SendChatMessage` | Command | *(features, M4)* | *(Twitch gateway, M3)* | Write to chat |
| `ServiceStateChanged` | Event | supervisor | *(manager UI, M5)* | A service is now `running`, `stopping`, `stopped` or `failed` |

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

On start:

1. For each enabled feature, in `app.toml` order, it creates a `FeatureContext` and calls the feature's `setup(ctx)`.
2. It checks that every enabled action has a handler, and fails startup otherwise.
3. It subscribes to `ActionTriggered` and calls the handler registered for `event.action`. Disabled and unknown actions are logged and ignored.

On stop, it cancels its own subscription and all subscriptions features made through their context.

### Overlay (`tg_overlay.OverlayService`, name `overlay`)

- Runs a FastAPI app on uvicorn inside the same event loop. It binds the port itself, so a port that is already taken makes only this service fail, instead of uvicorn exiting the whole process.
- Handles `PlayCue`. A `CueResolver` maps the cue key to the feature's `[cues.*]` config, producing a `CueMessage` (`cue`, `template_url`, `assets_url`, `duration_ms`, `data`). A `Broadcaster` sends it as JSON to every connected page.
- Routes: `/` (page), `/static/*` (page scripts and styles from `tg_overlay/web/`), `/ws` (WebSocket), `/assets/<feature>/<path>`. An `AssetResolver` checks the override folder first, then the feature's `assets/`, and refuses paths that leave those folders.
- The page logic is in `tg_overlay/web/overlay.js`; see [Overlay](../guide/overlay.md) for template rules.
- `bound_port` and the `listening` event expose the actual port. Tests use `port = 0` to get any free port.

## Configuration loading

`tg_runtime.ConfigStore(config_dir)` reads *sections*: `load("overlay", OverlaySettings)` merges defaults, then `config/overlay.toml`, then `TGAME_OVERLAY__*` variables, and validates the result with the model. Validation errors become a `ConfigError` with a readable message. Details for users are in [Configuration](../guide/configuration.md).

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
   4. Create the `InMemoryBus` and `Supervisor`, and add `GameHost` and `OverlayService` (with `overlay.toml` settings).
2. Any `ConfigError` so far: print it, exit code 2.
3. `asyncio.run(...)`: `supervisor.start_all()`, then wait forever (or run the dev console).
4. Ctrl+C or `quit`: `supervisor.stop_all()`.

## Testing

- `uv run pytest` runs all tests under `packages/`, `services/` and `features/`. Each package keeps its tests in its own `tests/` folder.
- Async tests are plain `async def test_...` functions (pytest-asyncio in auto mode).
- `test_service.py` in the overlay starts the real uvicorn server, because FastAPI's `TestClient` bypasses uvicorn and would miss server-level problems.
- `services/manager/tests/test_docs.py` checks that the documentation covers all settings and features.
