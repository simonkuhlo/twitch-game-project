# Architecture

The *why* behind these choices is in the [decisions](../decisions.md). This page describes how the system works today.

## Design principles

1. **Configuration over code.** Anything a streamer might want to tune (reward names and costs, cooldowns, card catalogs and packs, scene mappings, texts, timings) lives in structured, validated settings, not in code.
2. **Presentation is swappable.** Animations, images, sounds and overlay templates are assets referenced by key. Replacing one means changing a file or a config entry, never Python code.
3. **Features are self-contained.** A feature's game logic, actions, settings model, overlay templates, default assets, storage and pages live together in one package under `features/`. Adding, changing or removing a feature touches that package and the config, and nothing else.
4. **Infrastructure is feature-agnostic.** Gateways, overlay, game host and manager never mention a specific feature. They work on generic concepts (actions, triggers, cues, scenarios) that features declare.
5. **Settings are typed.** Every settings block is a Pydantic model, so config errors fail loudly at startup with a clear message, and the manager generates its settings UI from the models.

The test for all of this: **adding a new action or scenario needs a new folder under `features/` plus config, and zero edits anywhere else.** If a feature seems to need a change elsewhere, the generic feature API in `tg_runtime`/`tg_contracts` is extended instead.

```
 Twitch ──EventSub WS──► twitch_gateway ─┐            ┌─► overlay (web page → OBS Browser Source)
                         ▲  (rewards on/off)          │
 OBS ───obs-websocket──► obs_gateway ────┼──► BUS ◄───┼─► game host (features, player page, SQLite)
                                         │            │
                           manager ──────┘            │
                     (admin web UI, starts/stops services)
```

### Features, actions, cues and scenarios

| Concept | Defined in | What it is | Example |
|---------|-----------|------------|---------|
| **Feature** | code: `features/<key>/` | A package that declares actions, its settings model, cues and default assets, and registers handlers | `cards` |
| **Action** | code (declared by a feature) + config (its triggers) | Something a viewer can do, with one handler. Its triggers (a channel point reward, a chat command) are declared in config | `cards.open_pack`, `cards.duel` |
| **Cue** | config + asset files | A named piece of overlay presentation: template + assets + timing | `cards.pack_opened` |
| **Live cue** | config + asset files | Like a cue, but it changes while it is shown, until the feature ends it: script + assets | `overlay.countdown` |
| **Overlay** | config + asset files | A page of its own that a feature draws on: a script that stays loaded, and the stage it belongs to | `overlay.demo` |
| **Stage** | config only (`stage` of the overlays) | What overlays share that must not show something at the same time | `main` |
| **Scenario** | config only (`config/scenarios.toml`) | Which OBS scenes activate it and which actions are available while it is active | `lobby`: scenes `["Lobby", "Just Chatting"]`, actions `["cards.*"]` |

How a redemption flows: the game host publishes the active scenario with the triggers of its available actions (`ScenarioChanged`). The Twitch gateway creates or enables matching rewards and disables the rest. A redemption comes back as `ActionTriggered`. The game host calls the feature's handler, which publishes `PlayCue(...)` and asks for the redemption to be completed.

### Repository layout

```
pyproject.toml   workspace root, dev tools and their config, import-linter contracts
packages/        shared libraries, no feature knowledge (tg_contracts, tg_runtime)
services/        infrastructure, no feature knowledge: game, overlay, obs_gateway, twitch_gateway, manager
features/        one self-contained package per feature (currently cards)
config/          the streamer-editable configuration (TOML; *.local.toml is git-ignored)
assets/          optional, git-ignored overrides for feature assets
data/            git-ignored: databases, tokens, logs, and `<feature>/` for files a feature keeps itself
docs/            what the system does today, plus decisions and the housekeeping process
```

## Packages and allowed dependencies

```
features/cards ───────┐
                      ▼
services/game ────► packages/runtime ──► packages/contracts
services/overlay ─────┘ ▲ ▲
services/obs_gateway ───┘ │ ▲
services/twitch_gateway ──┘ │
services/manager ───────────┘  (+ imports the services above)
```

| Package | Import name | Role |
|---------|-------------|------|
| `packages/contracts` | `tg_contracts` | Message types. No logic |
| `packages/runtime` | `tg_runtime` | Bus, service lifecycle, settings loading, feature API (including what features contribute to the player page, `tg_runtime.web`), feature storage, structured logging, reconnect backoff, and what every web server shares: hardening and the embedded uvicorn server (`tg_runtime.webserver`), the frontend kit (`tg_runtime/kit/`) and `AssetResolver` (`tg_runtime.assets`: feature asset files: the override folder first, then the package, then folders the feature serves from its files folder). Depends on FastAPI, uvicorn and `websockets` (uvicorn's WebSocket support) |
| `services/game` | `tg_game` | Game host: sets up features, tracks the active scenario, routes actions, serves the player page (`tg_game.web`) |
| `services/obs_gateway` | `tg_obs_gateway` | Reads scene changes from OBS |
| `services/twitch_gateway` | `tg_twitch_gateway` | Channel point rewards, redemptions and chat via the Twitch API and EventSub |
| `services/overlay` | `tg_overlay` | Web server for the OBS overlay |
| `services/manager` | `tg_manager` | Composition root, the `tgame` command and the manager web UI |
| `features/<key>` | `tg_feature_<key>` | One feature each |

Rules (also in [CLAUDE.md](../../CLAUDE.md)):

- Services and features import only `tg_runtime` and `tg_contracts`. They never import each other, not even in tests.
- Only `tg_manager` imports services, because it wires them together. It never imports features; it discovers them.
- `packages/` and `services/` never mention a specific feature.

**These rules are checked** by [import-linter](https://import-linter.readthedocs.io/): `uv run lint-imports` builds the import graph of every package listed in `[tool.importlinter]` in the root `pyproject.toml` and checks three contracts:

| Contract | Type | What it says |
|----------|------|--------------|
| Infrastructure layers | `layers` | `tg_manager` > `tg_game` \| `tg_overlay` \| `tg_obs_gateway` \| `tg_twitch_gateway` > `tg_runtime` > `tg_contracts`. A layer may import the layers below it, never above. The `\|` makes the services *independent* siblings: they may not import each other |
| Features use only tg_runtime and tg_contracts | `forbidden` | No feature imports the manager or a service |
| Features don't import each other | `independence` | Every pair of features is unrelated |

A violation fails with the offending import chain, e.g. `tg_obs_gateway.service -> tg_overlay (l.12)`. Tests live outside the packages (`tests/` folders), so import-linter doesn't see them; the rule holds there too. Because import-linter only checks packages it is told about, each feature is listed by name in `root_packages` and the two feature contracts, and `services/manager/tests/test_boundaries.py` fails if an installed feature is missing there.

The last rule is about names, not imports, so `test_boundaries.py` checks it too: it searches every file under `packages/` and `services/` (code, templates, static files, `pyproject.toml`; not `tests/` or third-party `vendor/` code) for the key and package name of each installed feature, as a whole word in any case. Comments and docstrings may name a feature as an example; texts users see, such as CLI help, may not.

The repository is a **uv workspace**: every folder with a `pyproject.toml` under `packages/`, `services/` and `features/` is its own installable package. They share one lock file (`uv.lock`) and one virtual environment (`.venv`). The root `pyproject.toml` depends on `tg-manager` and on every feature, which is what makes `uv sync` install them.

## Messages and the bus

Components communicate only by publishing messages on the **bus** (`tg_runtime.bus`).

- **Messages** are immutable Pydantic models deriving from `Event` (something happened, past tense) or `Command` (please do something, imperative). Each gets a `message_id` (UUID) and a `created_at` timestamp (UTC).
- **`bus.publish(message)`** delivers the message to every handler subscribed to its class **or any base class**, and waits until all of them have finished. Handlers run concurrently, each as its own task. A handler that raises is logged and doesn't affect the publisher or other handlers.
- **Each handler runs in its subscriber's context.** `subscribe()` takes a snapshot of the current [`contextvars`](https://docs.python.org/3/library/contextvars.html) context, and `publish()` runs the handler's task in a copy of it (`asyncio.create_task(..., context=...)`). Without this, a handler would inherit the *publisher's* context, and the game host's log lines while handling a Twitch event would claim `service=twitch` (see [Logging](#logging)).
- **`bus.subscribe(MessageType, handler)`** returns a `Subscription`; `subscription.cancel()` ends it.
- **Commands have exactly one handler.** A second subscription to the same concrete command type raises `DuplicateCommandHandlerError`, and publishing a command nobody handles logs a warning. To *observe* commands without handling them (e.g. in tests or an event log), subscribe to the `Command` base class.

The only implementation is `InMemoryBus`: everything runs in one process. Code depends on the `EventBus` protocol, so a networked bus could be added later without changing any service.

### Message catalogue

| Message | Kind | Published by | Handled by | Purpose |
|---------|------|--------------|------------|---------|
| `ActionTriggered` | Event | Twitch gateway, dev console | game host | A viewer triggered `action` (e.g. `cards.open_pack`). Carries `viewer`, `source` (`channel_points`, `chat_command`, `dev`), optional `user_input`, `redemption_id` (channel points), `chat_message_id` (chat commands) and `args` (the used trigger's configured `args`, e.g. `{"pack": "starter"}`) |
| `SceneChanged` | Event | OBS gateway, dev console (`scene`) | game host, features that follow the scene | The live scene is now `scene`. Also published when only *reporting* the current scene |
| `CurrentSceneRequested` | Event | game host (on start) | OBS gateway | "Tell me the current scene"; answered with `SceneChanged` if OBS is connected |
| `ScenarioChanged` | Event | game host | Twitch gateway | The active `scenario` (or `None`), its available `actions` (without those their feature has switched off), and the `bindings` (action + trigger) platforms should offer now. Gateways enable exactly these and disable everything else |
| `CurrentScenarioRequested` | Event | Twitch gateway (after login) | game host | "Tell me the active scenario"; answered with `ScenarioChanged` |
| `BroadcasterIdentified` | Event | Twitch gateway (after login, and on request) | game host, manager | The account the system acts for is `broadcaster` (a `Viewer`); `channel_points` tells whether it can have rewards (`None`: unknown). The player page treats it as an admin and remembers it; the manager shows it on the setup page |
| `FeatureSettingsRequested` | Event | features (`ctx.read_settings`) | manager | "Tell me feature `feature`'s settings as saved"; answered with `FeatureSettingsReported` |
| `FeatureSettingsReported` | Event | manager | the requesting feature | `request_id` (the request's `message_id`), `settings` (the effective `[settings]` table; `None` for an unknown feature), `version`, `error`, `locked` paths, `triggers` (by action name; empty while the config is invalid) and `locked_triggers` (action names) |
| `SaveFeatureSettings` | Command | features (`ctx.save_settings`) | manager | Write feature `feature`'s whole `settings` table against `version`, with the settings page's checks |
| `SaveFeatureTriggers` | Command | features (`ctx.save_triggers`) | manager | Write all `triggers` of feature `feature`'s action `action` against `version`, with the same checks; answered with `FeatureSettingsSaved` |
| `FeatureSettingsSaved` | Event | manager | the requesting feature | `request_id`, `outcome` (`saved`, `unchanged`, `invalid`, `stale`), `message`, `problems` (paths inside what was saved: `settings` or the list of triggers), the new `version` |
| `FeatureSetupReported` | Event | game host (on start), features (`ctx.report_setup`) | manager | Feature `feature` has a guided setup (`title`, `page` in the admin area), and `ready` tells whether the feature can be used. The manager lists the setups on the setup page and the dashboard |
| `RestartSystem` | Command | game host (an admin asked for it in the admin area) | manager | Stop everything, read the configuration again, start everything. `requested_by` is for the log. The manager restarts in a task of its own: the game host that asked is stopped too |
| `BroadcasterRequested` | Event | game host (on start, if the player page is on) | Twitch gateway | "Tell me the broadcaster"; answered with `BroadcasterIdentified` once signed in |
| `OverlayPagesChanged` | Event | overlay | manager | `count` pages of `overlay` (`None`: the general one) are open now. The setup page and the dashboard show whether OBS has opened it |
| `PlayerLoggedIn` | Event | game host | manager | `viewer` logged in to the player page; `from_internet` tells whether at its HTTPS `public_url`. The internet setup shows that a login works there |
| `PlayCue` | Command | features, overlay (its test cue) | overlay | Show cue `cue` (e.g. `cards.pack_opened`) with `data`, for `duration_ms` if given (else the cue's configured duration) |
| `LiveCueStarted` | Event | features (`ctx.start_live_cue`), overlay (its countdown) | overlay | The live cue `cue` is shown from now on with `state`; `live_cue` identifies it in the messages that follow, `clock` (a `CueClock`: `time`, `running`) is the time it is at |
| `LiveCueUpdated` | Event | features (`LiveCue.update`), overlay | overlay | `changes` to the state (a JSON merge patch), `events` that just happened, and the `clock` if it is sent along |
| `LiveCueEnded` | Event | features (`LiveCue.end`, or when the game host stops), overlay | overlay | The live cue is over, with last `changes` |
| `LiveCuesRequested` | Event | overlay (on start) | `LiveCue`s that are shown | "Tell me the live cues"; each answers with `LiveCueStarted` and its current state |
| `OverlayReported` | Event | features (`Overlay.show`, `clear`, or as an answer), overlay (its demo) | overlay | The feature overlay `overlay` shows `state` now, all of it (`{}`: nothing), at `clock`. A new `run` means something new that replaces what was there |
| `OverlayUpdated` | Event | features (`Overlay.update`), overlay (its demo) | overlay | `changes` to the state of `run` (a JSON merge patch), `events` that just happened, and the `clock` if it is sent along |
| `OverlaysRequested` | Event | overlay (on start) | every `Overlay`, game host | "Tell me the feature overlays and the stages"; answered with `OverlayReported` and `StageChanged` |
| `StageChanged` | Event | game host | overlay, manager | Who has the stage `stage` (`running`) and who waits for it (`waiting`), each a `StageShow` (`show`, `overlay`, `title`, `since`) |
| `CancelShow` | Command | manager | game host | End the show `show` if it is still running on `stage` |
| `CompleteRedemption` | Command | features, game host | Twitch gateway | Fulfill or cancel (refund) a channel point redemption |
| `SendChatMessage` | Command | features | Twitch gateway | Write to chat as the broadcaster, optionally as a reply to `reply_to_message_id` |
| `ServiceStateChanged` | Event | supervisor | manager | A service is now `running`, `stopping`, `stopped` or `failed` (with `error`) |
| `OperatorPromptRaised` | Event | Twitch gateway (device code login) | manager | A service needs the streamer to do something: `key` (e.g. `twitch.login`), `service`, `text`, optional `url`. Shown as a banner until cleared; raising the same `key` again replaces it |
| `OperatorPromptCleared` | Event | Twitch gateway | manager | Prompt `key` is done (login confirmed, failed or the service stopped) |
| `ConnectionStateChanged` | Event | `ConnectionMonitor` in the OBS and Twitch gateways | manager | `service`'s connection to `target` (e.g. `OBS at ws://127.0.0.1:4455`) is now `connected` or `disconnected` (with `detail` and `retry_in_seconds`). Published on every change and every failed attempt. Informational: services reconnect by themselves |

The manager additionally observes *every* message by subscribing to the `Message` base class, for its event log.

**Request and reply.** The bus has no return values, so a question is a message and its answer another message whose `request_id` is the question's `message_id`. `tg_runtime.request(bus, message, ReplyType)` does both: it subscribes to the reply type, publishes, and returns the matching reply, or raises `NoReplyError` if none arrives. Because `InMemoryBus.publish` awaits every handler, a handler that answers at once has answered before `publish` returns; `reply_within` only covers answers that come later. Used for feature settings (above); `CurrentSceneRequested` and `BroadcasterRequested` are the older, fire-and-forget form (the answer is a normal event everyone may use).

The `...Requested` events exist because services start one after another: whoever starts later asks for the current state instead of relying on having seen the last change. This way the start order doesn't matter.

Supporting types: `Viewer` (`id`, `login`, `display_name`), the trigger specs `ChannelPointTrigger` and `ChatCommandTrigger` (union type `TriggerSpec`, see [configuration](../guide/configuration.md#actionsaction); both carry `args`, which gateways copy into `ActionTriggered`), and `ActionTriggerBinding` (an action key plus a trigger).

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
| `error(name)` | The error text while the state is `failed`, else `None` |

Cancelling a task raises `CancelledError` at whatever the service is currently `await`ing, which is why cleanup goes in `finally`. If `run()` raises, the service becomes `failed`, and the error is logged and published in `ServiceStateChanged`. Other services are unaffected, and a failed service can be started again. If `run()` returns on its own, the service becomes `stopped`.

The supervisor's task first calls `bind_log_context(service=name)`, so every line the service logs carries its name (see [Logging](#logging)).

### Reconnecting (`tg_runtime.reconnect`)

Services that talk to the outside (OBS, Twitch) must survive the other side going away. A failure that a retry can cure (connection refused or closed, timeouts, Twitch 5xx and 429) never ends `run()`; only problems a retry can't fix (wrong password, revoked login, missing permission) do, which makes the service `failed`.

- **`Backoff(initial, maximum)`**: exponential backoff. `next_delay()` returns `initial`, then doubles (capped at `maximum`), with ±10 % random jitter so clients that failed together don't retry in lockstep. `reset()` after a success.
- **`ConnectionMonitor(bus, service, target, backoff)`**: used in a reconnect loop. `await connected()` publishes `ConnectionStateChanged(state="connected")` and resets the backoff; `await failed(detail)` publishes `disconnected` with the delay, logs (one warning per outage, then DEBUG lines per attempt, and `Reconnected to ... after Ns` at the end) and then sleeps the delay.

```python
while True:
    try:
        async with connect(...) as connection:
            await monitor.connected()
            await use(connection)  # returns or raises when the connection ends
        detail = "closed by the other side"
    except (OSError, ConnectionClosed) as error:
        detail = str(error)
    await monitor.failed(detail)  # waits before the next attempt
```

### Game host (`tg_game.GameHost`, name `game`)

It gets the enabled features and a `ScenarioTable` (built from `scenarios.toml` by the manager, see `tg_game.scenarios`). On start:

1. For each enabled feature, in `app.toml` order, it creates a `FeatureContext` (with `storage.data_dir` from `app.toml`) and calls the feature's `setup(ctx)`.
2. It checks that every enabled action has a handler, and fails startup otherwise. Once all features are set up, it awaits what they registered with `ctx.on_start`.
3. It subscribes to `ActionTriggered`, `SceneChanged`, `CurrentScenarioRequested`, `BroadcasterIdentified`, `CancelShow` and `OverlaysRequested`, and announces the stages.
4. If the player page is enabled, it starts serving it (below), with what the features registered through `ctx.web(...)`, `ctx.admin(...)` and `ctx.guided_setup(...)`. Once it is served, it publishes a `FeatureSetupReported` for every guided setup.
5. It activates the fallback scenario (or none), publishes `ScenarioChanged`, then publishes `CurrentSceneRequested` (and `BroadcasterRequested` if the player page is on).

While running:

- **`SceneChanged`**: it looks up the scenario for the scene (or the fallback). If that differs from the active one, it switches and publishes `ScenarioChanged`.
- **A feature switches an action** (`ctx.switch_action`): routing follows at once. If that changes the available actions (what the scenario offers minus what is switched off), it publishes `ScenarioChanged` in a background task, because publishing waits until the Twitch gateway has updated the rewards. Several switches in a row are published once ([decision #182](../decisions.md)).
- **`ActionTriggered`**: unknown and disabled actions are logged and ignored. Actions the active scenario doesn't offer, or their feature has switched off, are ignored too, and a channel point redemption is refunded with `CompleteRedemption(outcome="canceled")`. Otherwise the feature's handler runs inside `log_context(action=..., viewer=..., redemption=...)`. If the handler raises, the error is logged and a channel point redemption is refunded (if the handler had completed it already, the Twitch gateway ignores the second completion).
- **`CancelShow`**: the show is ended (see [Stages](#stages)). If an action handler fails because of that, or because the stage wasn't free in time, it is not an error in the log, and a redemption is refunded.
- **`CurrentScenarioRequested`**: it republishes `ScenarioChanged`.
- **`BroadcasterIdentified`**: it hands the broadcaster to the player page (`PlayerWeb.set_broadcaster`), which stores it in `data/web.sqlite3` and then makes it an admin: stored first, so the game stopping in between never leaves an admin that is not remembered.

`GameHost.scenario` and `GameHost.available_actions` expose the current state (used by the dev console's `status`). On stop, the host ends all shows on the stages, cancels its subscriptions and all subscriptions features made through their context, and closes the features' databases. It does the same when starting fails, e.g. because one feature's `setup` raises: the features set up before it, and what the failing one had already opened, are closed.

#### Stages

`tg_runtime.Stages` (in `tg_runtime/stages.py`) decides who may show something big. The manager builds one from the `stage` of every feature overlay and hands it to the game host, which gives it to the features (`ctx.stage`) and owns it from then on; the demo overlay uses the same one. It is in the game and not in the overlay service, because features wait for it before they decide something, and because it has to work while no overlay runs.

- Each stage is a list of bookings in the order they came; the first has the stage. A booking belongs to the asyncio task that made it, and a task can have only one: with two, a show could wait for itself, or two for each other.
- **Cancelling** is `task.cancel()`, like `asyncio.timeout()` does it: the block sees a normal `CancelledError` and can clean up, and where it ends that becomes a `ShowCancelledError`. `task.cancelling()` and `task.uncancel()` tell this cancellation from another one (the game stops): that one always wins and goes on.
- `StageChanged` is published in the background. A show never waits for somebody who only wants to know about it.

**Player page** (`tg_game.web`, settings `web.toml` → `WebSettings`): a FastAPI app on uvicorn in the same event loop, served by the game host because feature routes call feature code directly (decision #56). `PlayerWeb.serving(contributions, admin_contributions)` binds the port itself (a taken port is an `OSError`, so a failed `game` service, not an exit) and stops with the host, waiting at most 3 seconds for unfinished requests. See [Player page](../guide/player-page.md) for what users see.

**Admin area** (`/admin`, `tg_game.web.admins`): on every request the server's middleware puts `request.state.admin` next to the viewer, from an `AdminPolicy` (the broadcaster plus `admins` from `web.toml`; dev ids only when listed by id). `/api/admin/menu` (the features' pages, tools and player tabs), `/api/admin/players?q=&sort=&limit=` (every feature's `find_players` concurrently, merged by id, sorted by relevance or a column, then cut) and `/api/admin/players/<id>` need `CurrentAdmin`; each feature's admin router is included under `/f/<feature>/api/admin/` with `dependencies=[Depends(require_admin)]`, so no feature route can forget the check. A request from the internet (its `Host` is that of an HTTPS `public_url`, or a proxy added `X-Forwarded-For`) is never an admin's unless `admin_from_internet` is on. The server answers every address below `/admin` with the same page (`static/admin.js`), which shows what the address names. It knows no feature: it imports the modules by URL and renders their `PlayerTab`, `AdminPage` or `SetupPage` (guided setups, `/admin/setup/<feature>`). See [Writing a feature → Admin area](writing-features.md#admin-area).

**The operator** (`operator.py`): the streamer can use the admin area without a login, coming from the manager. `PlayerWeb.operator_link(page)` creates a random token, keeps only its hash, in memory, and returns `/login/operator/<token>`. Opening that works once and within `operator_link_seconds`; the server sets the cookie `tgame_operator` (with the `cookie_prefix` of `web.toml`; like the login cookie; its hash is in the table `operator_sessions`, for `operator_hours`) and redirects to the page. `request.state.admin` is then an `Admin` with `login = OPERATOR` and no `viewer`, so nothing can take the operator for a player. Link and session only count if the request comes from this computer (`on_this_computer`: a loopback client address or the server's own, and no `X-Forwarded-For`), also with `admin_from_internet`. The manager gets the link by a direct call, not over the bus: every bus message is shown in the event log, where the link could be copied. `POST /api/admin/restart` (admins) publishes `RestartSystem`; the page then waits until `GET /api/reach` answers with a new `run` (`restartSystem()` in `player.js`).

| Module | Contents |
|--------|----------|
| `server.py` | `create_app()` connects the parts below; the order counts, because routes match in it. `PlayerWeb`: starts and stops the server |
| `access.py` | `Access`: the middleware that finds out who sends a request, and whether it comes from the internet. `GET /api/session`, `GET /api/reach`, `POST /api/logout` |
| `login.py` | The ways to log in: redirect, device code, dev login and the manager's one-time link |
| `admin_area.py` | `/api/admin/*` (menu, restart, players) and the features' admin routers |
| `players.py` | The admin area's player list: asks every feature, merges, ranks and sorts |
| `pages.py` | The shell pages (`static/`), and what every feature contributes: its router under `/f/<key>/api/`, its assets under `/f/<key>/assets/` (through an `AssetResolver`, so `assets_override_dir` wins like in the overlay; no caching), its pages under `/f/<key>/` (`PageFiles`). `may_return_to()`: a login only returns to `/`, `/admin`, a feature's page or an address below those |
| `sessions.py` | `SessionStore`: `data/web.sqlite3` (a `FeatureStorage`), table `sessions` (SHA-256 of the cookie token, viewer id/login/name, expiry), and `operator_sessions` (hash and expiry) |
| `operator.py` | `OperatorLinks` (one-time links) and `on_this_computer(request)`, see above |
| `twitch_login.py` | `TwitchLogin`: device code flow (`start_device`, `poll_device`), authorization code flow with PKCE (`authorize_url`, `token_from_code`), and `viewer_from_token`: `GET /oauth2/validate` (the token must belong to our `client_id`), `GET /helix/users` for the display name, then `POST /oauth2/revoke`. No scopes are requested. Network errors, 5xx and 429 raise `LoginUnavailableError` (a `LoginFailedError` that asking again can cure); a missing display name falls back to the login |
| `static/` | `player.js` (re-exports the [frontend kit](#frontend-kit) and adds `<Page>`, `useSession()` and the login components), `player.css`, `index.html` (start page), `admin.html`/`admin.js` (admin area) |
| `themes.py`, `themes/` | Themes: `/theme.css`, imported by `player.css`, is the shared `theme.css` plus the stylesheet of the viewer's theme (cookie), else of today's season or the default. The server picks it, so the page is never drawn in the wrong look first. `GET`/`POST /api/theme` list and choose |

The app is hardened like every web server ([Web servers](#web-servers-tg_runtimewebserver)): mutating requests need the `X-Tgame` header, Host names are checked while bound to a loopback address (the name in `public_url` is trusted too). A middleware sets `request.state.viewer` from the session cookie (`tgame_session`, or another `cookie_prefix`; `HttpOnly`, `SameSite=Strict`, `Secure` at an HTTPS `public_url`). Feature routes read it with the `CurrentViewer` dependency from `tg_runtime.web`, which answers `401` if nobody is logged in. The [frontend kit](#frontend-kit) is served at `/static/common/`.

The device code login keeps pending logins in memory (id → device code, expiry, poll interval; at most 200); the page polls `POST /api/login/device/{id}`, and the server asks Twitch at most once per interval Twitch allows (`slow_down` adds 5 s). When Twitch is unavailable the login stays `pending`, with a message for the page; if the viewer had confirmed already, the token is kept with the pending login, because Twitch hands it out only once.

The redirect login (`GET /login/twitch?next=<page>`) keeps nothing on the server. A `SameSite=Lax` cookie holds a random `state`, the PKCE *verifier* and the page to return to; Twitch gets the state and the verifier's SHA-256 hash. Twitch sends the browser back to `GET /login/callback` with a one-time `code`. The server compares the state, trades code + verifier for a token (`POST /oauth2/token`), and redirects to the page, with `?login=<reason>` if it failed. The verifier replaces the client secret a public client doesn't have. The login runs at the address it started from (`localhost` or `public_url`), because cookies belong to one host name; only known pages are accepted as `next`.

`GET /api/reach` answers `{run, admin_open}` to anyone: `run` is random and new for every built system (`PlayerWeb.run_id`), `admin_open` tells whether admins could use the admin area from where the request comes from. The manager uses it to check that a public address leads to this game.

The composition root hands the game host a `PlayerWeb` with a `TwitchApp` (client id and endpoints from `twitch.toml`), so `tg_game` never imports the Twitch gateway.

**Feature storage** (`tg_runtime.storage.FeatureStorage`): `ctx.open_storage(migrations)` creates one per feature, for the file `<data_dir>/<key>.sqlite3`. All access goes through `run(fn)`, which executes `fn(connection)` inside a transaction on a single-thread `ThreadPoolExecutor` that owns the connection (the stdlib `sqlite3` driver is synchronous, and SQLite connections belong to one thread). On first use it opens the file and applies outstanding migrations, tracked with `PRAGMA user_version`. See [Writing a feature → Storage](writing-features.md#storage).

**`ScenarioTable`** is built once at startup. It expands action patterns with `fnmatch` against the enabled action keys, keeping config order and dropping duplicates. It rejects a scene listed in two scenarios and an undefined fallback (`ConfigError`), and warns about patterns that match nothing. `for_scene(scene)` returns the scenario for an exact scene name, otherwise the fallback.

### OBS gateway (`tg_obs_gateway.ObsGateway`, name `obs`)

Added only if `obs.toml` has `enabled = true`.

- `protocol.py` is a minimal **obs-websocket v5** client built on the `websockets` library, with no OBS-specific dependency. Messages are JSON `{"op": <opcode>, "d": {...}}`. The handshake goes: server *Hello* (op 0, with an auth challenge if a password is set), then client *Identify* (op 1: RPC version, `eventSubscriptions` bit flags, auth response), then server *Identified* (op 2). The auth response is `base64(sha256(base64(sha256(password + salt)) + challenge))`, so the password itself is never sent. A wrong password makes OBS close the connection with code 4009.
- The gateway subscribes only to the *Scenes* event category (`1 << 2`). It reacts to the `CurrentProgramSceneChanged` event (op 5). After connecting, and on every `CurrentSceneRequested`, it sends a `GetCurrentProgramScene` request (op 6) and reports the answer (op 7). Both become `SceneChanged`.
- `run()` loops: connect, run the session, and when it ends or fails, `ConnectionMonitor.failed()` waits with backoff (`reconnect_seconds` doubling up to `reconnect_max_seconds`) before the next attempt. After a reconnect it asks for the current scene again, so a scene switch made while disconnected is picked up. Authentication problems (`ObsAuthError`) are not retried; they fail the service.
- The `connected` event is set while a session is established (for tests; the UI uses `ConnectionStateChanged`).
- Protocol reference: [obs-websocket protocol.md](https://github.com/obsproject/obs-websocket/blob/master/docs/generated/protocol.md).

### Twitch gateway (`tg_twitch_gateway.TwitchGateway`, name `twitch`)

Added only if `twitch.toml` has `enabled = true` (which requires `client_id`). Like the OBS gateway, it is our own small client: `httpx2` for HTTP and `websockets` for EventSub, no Twitch library. User docs: [Twitch](../guide/twitch.md).

| Module | Role |
|--------|------|
| `auth.py` | `TwitchAuth`: **Device Code Flow** login (`POST /oauth2/device`, then poll `POST /oauth2/token` until the user confirms; no client secret, no redirect server), token storage (`TokenStore`, JSON in `token_file`), refresh (`grant_type=refresh_token`; refresh tokens of public clients are single-use, so the new pair is saved at once and a lock prevents concurrent refreshes; only a refusal discards the stored login, 5xx and 429 don't), `validate()` on start and hourly as Twitch requires. Required scopes are the `SCOPES` constant; a stored token lacking one triggers a new login |
| `helix.py` | `Helix`: the API calls we use (custom rewards, redemption status, chat messages, EventSub subscriptions). Sends `Client-Id` and `Authorization: Bearer`, and on a 401 refreshes the token and retries once. HTTP errors, also those of the refresh, become `TwitchApiError`; its `temporary` tells whether a retry can help (5xx, 429) |
| `eventsub.py` | `run_session()`: one **EventSub WebSocket** connection. Waits for `session_welcome`, calls back to subscribe (Twitch closes sessions without subscriptions after 10 s), then handles `notification`, `session_keepalive` (no message for keepalive timeout + 5 s → `EventSubClosed`), `session_reconnect` (open the new URL, wait for its welcome, close the old one; subscriptions carry over) and `revocation`. Skips message ids it has already seen |
| `rewards.py` | `plan_sync()`: a pure function comparing wanted (action, trigger) pairs with the rewards our client ID owns, matched by case-insensitive title. Produces `Create`, `Update` (differs or disabled), `Keep` and `Disable` steps. Rewards are never deleted |
| `ledger.py` | `Ledger`: the gateway's SQLite database (`state_file`, via the same `FeatureStorage` features use). Table `rewards` (reward id → action and the trigger's `args` as JSON, for every reward we ever created) and table `redemptions` (id, reward id, state, outcome, time). See below |
| `service.py` | `TwitchGateway`, wiring it together |

`run()`:

1. Subscribes to `ScenarioChanged`, `CompleteRedemption` and `SendChatMessage`.
2. Opens the ledger, loads the reward → action table from it and forgets finished redemptions older than `redemption_history_days`.
3. Signs in, retrying with backoff while Twitch can't be reached. If a device code login is needed, `TwitchAuth` calls back with the URL and code, and the gateway publishes `OperatorPromptRaised(key="twitch.login")`; when sign-in ends (confirmed, failed or cancelled) it publishes `OperatorPromptCleared`. Then it publishes `CurrentScenarioRequested`.
4. Runs the EventSub loop next to the hourly validation (which retries after a minute on network errors). Each session subscribes to `channel.channel_points_custom_reward_redemption.add` and `channel.chat.message` for the broadcaster (a rejected subscription is logged and the others stay; only if all are rejected does the session fail; a temporary error on any of them ends the session, to subscribe to everything again), then syncs the rewards, reports `connected` and starts the **catch-up** in the background. Network errors, Twitch 5xx and 429 go to `ConnectionMonitor.failed()` (backoff); other API errors and a revoked login fail the service.
5. On stop, disables all rewards it owns (best effort, 5 s limit).

While running:

- **`ScenarioChanged`**: remembers chat command → action and args from the bindings, then syncs rewards under a lock, using the most recent bindings: one `GET` of our rewards, then a `POST`/`PATCH` per step. If a network error, 5xx or 429 leaves something undone, one background task repeats the sync with backoff (always with the latest bindings) until it works; a sync that succeeds meanwhile cancels it. It remembers reward id → action and args (in memory and in the ledger), also for rewards it later disables, so a redemption that slips in while a reward is being hidden still reaches the game host, which refunds it.
- **Redemption notification** of a known reward with status `unfulfilled`: `ledger.claim()` inserts the redemption as `triggered` unless it is already there (`INSERT ... ON CONFLICT DO NOTHING`, one statement, so of two concurrent deliveries exactly one wins), and only the winner publishes `ActionTriggered(source="channel_points")` with the reward's action and args. Rewards we don't own are ignored.
- **Chat notification** starting with `command_prefix`: the first word (case-insensitive) is looked up in the current chat commands; the rest becomes `user_input`. Publishes `ActionTriggered(source="chat_command", chat_message_id=..., args=...)`.
- Notifications are handled in background tasks, so a slow action never delays reading the socket past the keepalive deadline.
- **`CompleteRedemption`**: `ledger.owe()` records the outcome (state `owed`) and returns the previous entry: if that was already `owed` or `done`, this is a second completion and is ignored. Then `PATCH .../redemptions` with `FULFILLED` or `CANCELED` (refund); the reward id comes from the ledger, so this works after a restart too. On success, or on a 4xx that no retry can fix (e.g. completed by hand meanwhile), the entry becomes `done`. On network errors, 429 or 5xx it stays `owed`.
- **Catch-up** (after every new EventSub session, one at a time): send every `owed` outcome; then, for each of our rewards, list the redemptions waiting in the queue (`GET .../redemptions?status=UNFULFILLED`, paginated). Those not in the ledger were missed (EventSub doesn't replay events from while we were disconnected) and are handled as `pending_redemptions` says: `process` claims them and publishes `ActionTriggered` like a notification, `refund` claims and cancels them, `ignore` records them as `ignored`. Those in the ledger as `triggered` are being handled or were interrupted by a crash; they are never triggered again.
- **`SendChatMessage`** → `POST /chat/messages` with the broadcaster as sender. Fails (logged) while offline; chat isn't queued.

Redemption states in the ledger:

```
             claim()                owe()                Twitch confirmed
 (unknown) ──────────► triggered ──────────► owed ──────────────────────► done
     │                                         ▲  network error: stays owed,
     │ pending_redemptions = ignore            │  sent again by the next catch-up
     └──────────────────► ignored ─────────────┘
```

`listening` is set while EventSub is connected and subscribed; `caught_up` once a catch-up has finished (cleared while the next one runs). Tests wait for these events, never for a fixed time; their timeouts only guard against hangs. Tests (`services/twitch_gateway/tests`) replace the network with `httpx2.MockTransport` (a fake Helix and OAuth server) and a local `websockets` server playing EventSub.

References: [EventSub WebSocket](https://dev.twitch.tv/docs/eventsub/handling-websocket-events/), [Device Code Flow](https://dev.twitch.tv/docs/authentication/getting-tokens-oauth/#device-code-grant-flow), [Helix reference](https://dev.twitch.tv/docs/api/reference/).

### Overlay (`tg_overlay.OverlayService`, name `overlay`)

- Runs a FastAPI app on uvicorn inside the same event loop. It binds the port itself, so a port that is already taken makes only this service fail, instead of uvicorn exiting the whole process.
- Handles `PlayCue`. A `CueResolver` maps the cue key to the feature's `[cues.*]` config, producing a `CueMessage` (`cue`, `template_url`, `assets_url`, `duration_ms`, `data`). A `Broadcaster` sends it as JSON to every connected page.
- Every page has its own queue and a task that sends from it, so messages arrive in order and a page that hangs holds up nobody. A page more than 1000 messages behind is disconnected; it connects again and gets the current state.
- **Live cues** (`tg_overlay.live`): the service keeps the current state of each and applies every `LiveCueUpdated` to it, so what it keeps doesn't grow with the cue's length. The first message to a page is `live_cues`: all there are, with their state and clock as of now; the page removes any other it still shows. Then come `live_start`, `live_update` and `live_end`. The page's `live.js` loads the script as a module, applies the changes itself and tells the script one after another. The feature's `LiveCue` object keeps the state too, so an overlay service that was restarted asks for it (`LiveCuesRequested`).
- **Feature overlays** (`tg_overlay.pages`): every overlay has a `Broadcaster` of its own, so its pages get only its messages. The service keeps the state of each and applies every `OverlayUpdated` of the current `run` to it. A page first gets `overlay` (`script_url`, `assets_url`, `run`, `state`, `clock` as of now, `buffer_ms`, `stage_taken`), again for everything new that is shown, and then `update` and `stage`. The page's `feature-overlay.js` starts the script once and tells it one thing after another; something new gets a new clock, but only once the last moments of the old one were shown. `Overlay` in `tg_runtime` is the feature's side; it answers `OverlaysRequested` after the service was restarted. Page scripts share `connection.js` and `merge-patch.js` with the general overlay.
- Routes: `/` (page), `/o/<feature>/<overlay>` and `/ws/<feature>/<overlay>` (a feature overlay and its WebSocket; `404` for one that isn't configured), `/static/*` (page scripts and styles from `tg_overlay/web/`, sent with `Cache-Control: no-cache` so an updated script reaches OBS on the next load), `/static/common/*` (the [frontend kit](#frontend-kit): `theme.css`, `cues.css`, `template.js` and `cue-clock.js` for the page, all of it for the scripts of live cues), `/theme.css` (the file set as `theme_css`, an empty stylesheet when it isn't set, no caching), `/ws` (WebSocket), `/assets/<feature>/<path>` (no caching at all). Hardened like the other web servers ([Web servers](#web-servers-tg_runtimewebserver)): trusted Host names while bound to a loopback address, and the WebSocket accepts only pages of the overlay itself (OBS loads it from there). An `AssetResolver` (from `tg_runtime`, shared with the player page) checks the override folder first, then the feature's `assets/`, and refuses paths that leave those folders. Folders with a feature's own files (`served_folders`) come last, and scripts in them are never served, because such files may come from other people.
- The page logic is in `tg_overlay/web/overlay.js`, the template engine in the kit's `template.js`; see [Overlay](../guide/overlay.md) for template rules.
- When it stops, it waits at most 2 seconds for open pages. Without a limit it could wait forever: on Windows, asyncio may never report a connection that was cut off (OBS crashed) as closed.
- `bound_port` and the `listening` event expose the actual port. Tests use `port = 0` to get any free port.

## Web servers (`tg_runtime.webserver`)

The manager UI, the player page and the overlay are FastAPI apps on uvicorn inside the system's event loop. What they have in common is in `tg_runtime.webserver`, used by all three (decisions #34, #59, #77):

| Name | What it does |
|------|--------------|
| `harden(app, host=..., revalidate=("/static/",), trusted_names=())` | Adds `TrustedHostMiddleware` (only loopback names and `trusted_names` in `Host` while bound to a loopback address, against DNS rebinding; any name otherwise), refuses requests other than `GET`/`HEAD` without an `X-Tgame` header with `403` (a page from another origin can't send one without a CORS preflight, which we never answer), and sends `Cache-Control: no-cache` for the `revalidate` path prefixes unless a route set its own |
| `accept_same_origin(websocket)` | Accepts a WebSocket only if its `Origin` matches `Host` (or there is no `Origin`: not a browser); closes others with `1008`. Browsers don't apply CORS to WebSockets, so this is the only guard |
| `EmbeddedServer(app, host=, port=, graceful_timeout=3)` | `async with` serves the app; it binds the port itself, so a taken port is an `OSError` (a failed service) instead of uvicorn calling `sys.exit()`, and it leaves Ctrl+C to the CLI. `port` is the bound port (useful with `0`); `wait()` blocks until it stops. When it stops, it waits at most `graceful_timeout` seconds for open connections, then cancels their requests, so an unfinished request can't keep a service from stopping |
| `mount_kit(app)` | Serves the [frontend kit](#frontend-kit) at `/static/common/`. Mount it before the app's own `/static` |
| `PageFiles(directory)` | Serves a folder of pages whose `index.html` shows a whole tree of addresses: a request for a page (`Accept: text/html`) that names no file gets `index.html`; missing scripts, and everything below `api/` and `assets/`, stay a `404` |
| `local_url(host, port)` | The URL that opens a server on this computer: loopback and wildcard addresses (`0.0.0.0`) become `localhost`. The only place that turns a bind address into a link; used for log lines, `tgame check`, the manager's links and, without `public_url`, the links viewers get (`PlayerWeb.page_url`) |
| `NO_STORE`, `LOOPBACK_HOSTS`, `WILDCARD_HOSTS`, `CSRF_HEADER`, `is_loopback()`, `is_wildcard()` | The constants behind it |

**Accepting connections.** `EmbeddedServer` doesn't let uvicorn listen, it accepts the connections itself (`loop.sock_accept()`) and hands them to uvicorn's protocol. uvicorn uses `loop.create_server()`, and on Windows that closes the *listening* socket after any error while accepting (`_start_serving` in `asyncio/proactor_events.py`). One client that drops its connection at the wrong moment is enough: the service would go on running, but nobody could connect until it is restarted. Now such a connection is skipped. asyncio may still log it as `Task exception was never retrieved` with `WinError 64`; that is harmless. If accepting fails 100 times in a row, there is a warning in the log, and the server keeps trying.

`packages/runtime/tests/test_webserver.py` covers the hardening once; each server's tests check it is applied.

## Frontend kit

The manager and the player page share one frontend stack: Preact + htm as ES modules, no build step and no Node.js (decisions #58, #78). It ships as package data of `tg_runtime` (`tg_runtime/kit/`), and both servers serve it at `/static/common/`. Pages import it by URL:

```js
import { html, render, useState, api, useSocket, ActionButton } from "/static/common/kit.js";
```

| File | Contents |
|------|----------|
| `kit.js` | The entry point: re-exports everything below plus `html`, `render` and the hooks |
| `vendor/htm-preact.js` | htm + Preact, vendored (versions, licenses and how to update in `vendor/README.md`) |
| `api.js` | `api(method, path, body)` with the `X-Tgame` header; the body is sent as JSON, a `File` or `Blob` as it is; throws `ApiError` (`.status`, `.detail` as the server sent it, `.errors` from the manager's error shape, `.body`) |
| `socket.js` | `useSocket(path, onMessage)`: a WebSocket to the page's own server as a hook, reconnecting with a growing pause (0.5 s up to 8 s); returns whether it is connected |
| `components.js` | `ActionButton` (runs an async action, disabled meanwhile, optional `confirm`), `StatusPill`, `Banner`, `loadStyles(href)`. They render class names only; each UI's stylesheet styles them |
| `router.js` | Pages with addresses without loading the page again: `useRouter(prefix)` (links below the prefix), `useLocation()`, `pathBelow(path, base)`, `navigate(url)`, `useQueryState(defaults)` (search and filters in the address), `useLeaveGuard(dirty, question)`. Used by the admin area and the cards page; the manager's app shell has its own |
| `lists.js` | `SearchBox`, `Choice` (a dropdown), `DataTable` with sortable columns, `nextSort`. They only show and report; the page filters and sorts, itself or on the server |
| `wizard.js`, `wizard.css` | What guided setups are made of: `Wizard` (the steps and the open one, whose key is in the address), `Status`, `useProblem`, `Copy`. Used by the manager's setups and the features'. Not part of `kit.js`; loads its styles itself |
| `form/` | The [schema form](#the-schema-form) |
| `theme.css` | The shared look: `--tg-*` design tokens (colours, radius, shadow, font). The overlay page links it, the player page gets it through its `/theme.css`; see [Overlay → Theme](../guide/overlay.md#theme) |
| `template.js` | `renderTemplate(source, data)`: the [cue template](../guide/overlay.md) engine, for the overlay page and for tools that preview cues. Not part of `kit.js` |
| `overlay.js` | [Building blocks](../guide/overlay.md#building-blocks-for-scripts) for the scripts of feature overlays: `fitScreen`, `preload`, `fadeOut`, `Effects`. Not part of `kit.js` |
| `cues.css` | The stage cues are shown on and the building blocks every cue may use. Same users |
| `cue-clock.js` | `CueClock`: follows a pausable clock on the server, a little behind it. The overlay pages give one to the script of every [live cue](../guide/overlay.md#live-cues) and [feature overlay](../guide/overlay.md#feature-overlays). Not part of `kit.js` |

The player page's `/static/player.js` re-exports the kit, so feature pages that import from it keep working. The overlay serves the kit too, but its page uses only `theme.css`, `cues.css`, `template.js` and `cue-clock.js` from it; the scripts of live cues and feature overlays may import anything.

### The schema form

`form/form.js` exports `SchemaForm`, an editing form generated from a JSON schema as Pydantic writes it (decision #32). The manager's settings page uses it; it knows nothing about specific settings, and any page can use it:

```js
import { SchemaForm, firstUnreadable } from "/static/common/form/form.js";
html`<${SchemaForm} schema=${schema} value=${value} onChange=${setValue}
  overrides=${[{ path, source }]} secrets=${[path]} errors=${[{ path, message }]} />`
```

It is a **controlled component**: it shows `value` and reports each edit as a whole new value through `onChange`; the caller keeps the value and compares it to decide whether something changed. Values in `overrides` (from a `.local.toml` file or environment variables) and `secrets` are read-only with a note. `errors` (from a refused save) are shown at the deepest field they belong to; a path with a union tag in it (`…, 0, "channel_points", "cost"`) is also tried with one part left out, and collapsed items holding an error open. A field that can't be read (invalid JSON in a text box) holds an `Unreadable`; `firstUnreadable(value)` finds it before saving.

| File | Contents |
|------|----------|
| `form.js` | `SchemaForm`: the context every control reads (definitions, locks, error placement) |
| `control.js` | The dispatcher: `Control` picks a component by the schema's **shape**, `Field` is the labelled row (key, help text from the docstring, lock note, errors). `shapes()` is the registry |
| `scalars.js` | `checkbox`, `number` (unparseable input goes to the server as typed, so validation names the field), `text` (password box for secrets, a text area for long values), `choice` (enums and `Literal`s), `constant`, and the JSON box for anything unknown |
| `containers.js` | `object` (one field per property), `table` (`dict[str, X]`: editable keys, add, remove), `list` (move, remove, add; lists of objects show collapsible items named after their `name`/`title`/`id` live while typing, with duplicate, and from 6 items a filter and expand/collapse all) |
| `unions.js` | `optional` (`X | None`: a "set" checkbox), `tagged union` (a select for the discriminator, then the variant's fields; switching keeps the fields both variants share), other unions as the JSON box |
| `schema.js` | Reading schemas: `$ref`s, unions, discriminators, blank values for new items |
| `form.css` | Its styles, loaded by `form.js`; colours come from the page's CSS variables |

A shape is `{ name, matches(schema, defs), component, wide?(schema, defs) }`; the first match in `shapes()` edits the value. **Supporting a new kind of schema** = one component and one entry in `shapes()`.

## Configuration loading

`tg_runtime.ConfigStore(config_dir)` reads *sections*: `load("overlay", OverlaySettings)` merges defaults, then `config/overlay.toml`, then `config/overlay.local.toml`, then `TGAME_OVERLAY__*` variables, and validates the result with the model. Validation errors become a `ConfigError` with a readable message. Details for users are in [Configuration](../guide/configuration.md).

Feature configuration (`tg_runtime.features`):

1. `FeatureDefinition.load(store, data_dir=...)` reads the feature's `defaults.toml` and layers `config/features/<key>.toml` and `TGAME_FEATURES__<KEY>__*` on top.
2. The result is validated as a generic `FeatureConfig` (`settings` dict, `actions: dict[str, ActionConfig]`, `cues: dict[str, CueConfig]`, `live_cues: dict[str, LiveCueConfig]`, `overlays: dict[str, OverlayConfig]`).
3. `settings` is then validated with the feature's own `settings_model`.
4. The result is a `LoadedFeature`, which also knows the feature's files folder (`files_dir`, `<data_dir>/<key>/`).
5. The feature's own `validate` checks it, if it has one (see [Checking the configuration](writing-features.md#checking-the-configuration)). It may read the files folder, so a broken file there fails here too.

`FeatureDefinition.config_model()` builds (with Pydantic's `create_model`) a subclass of `FeatureConfig` whose `settings` field has the feature's settings model as its type. It describes a whole feature file in one model; the manager uses it for the settings form's JSON schema and for validating edits.

Settings models set `use_attribute_docstrings=True`, so the docstring below a field becomes its `description` in the JSON schema, which the settings form shows as help text. A tagged union (a list of `Card`s, a `TriggerSpec`) becomes a select for its tag field (`kind`, `type`) followed by the chosen variant's other fields. The options come from the schema's `discriminator.mapping`, so one variant may stand for several tag values (`RuleCard` covers `passive` and `consumable`). Switching the tag keeps the fields both variants share.

### Manager (`tg_manager`)

The manager is not a supervised service: it hosts the system and must outlive it.

| Module | Role |
|--------|------|
| `system.py` | `build_system()` (see below) and `config_sections()`: the list of editable config files (`ConfigSection`: key, title, model, shipped defaults, package versions), ending with one per *installed* feature; `feature_versions()` reads each feature's package and version from its entry point |
| `manager.py` | `Manager`: holds the current `System`, builds it, starts and stops it, feeds the UI. `ManagerSettings` and `LogSettings` (`manager.toml`). `UiLogHandler` forwards log records to the UI |
| `internet.py` | Opens the player page's public address like a visitor and tells whether this game answers, or why not (`Reached`) |
| `setup.py`, `setup_record.py` | The guided setup: what its steps do, and whether it was finished (`<data_dir>/setup.json`) |
| `logs.py` | Where log lines go: console handler (`setup_console`) and the rotating JSON-lines file (`apply_settings`) |
| `config_editor.py` | `ConfigEditor`: the layered view of a section and saving edits to its file (`save`, `replace=True` for a new file, `save_many` for several sections with one system check) |
| `config_transfer.py` | `ConfigTransfer`: export of a section or all sections as TOML with a `tgame_export` header, and import (`add`/`override`/`replace`, lists merged by `id`) into an edited value that is saved like a form edit (decisions #98–#100) |
| `version.py` | `tgame_version()`: the version of the running code, from the clone's release tags (`git describe`), or the package's version without git; `release_of()` drops the commit part (decision #128, [releases](workflow.md#releases)) |
| `config_cli.py` | `tgame config export\|import` on top of `ConfigTransfer` |
| `api.py` | The contract with the browser: Pydantic models of every HTTP body and WebSocket message (see below) |
| `web/` | `create_app()` and `WebServer` (`__init__.py`, uvicorn in the same event loop via `EmbeddedServer`), one router module per area: `system.py` (`/api/state`, start/stop, cancelling a show, `/api/admin-link`), `config.py` (`/api/config`, plus `…/export` and `…/import` per section and for all sections), `ws.py` (`/ws`), `pages.py` (every other path answers with the app shell), and `errors.py` (one error shape) |
| `web/static/` | The browser side, ES modules on the [frontend kit](#frontend-kit): `index.html` + `app.js` (the app shell), `pages.js` (the page registry), `dashboard.js`, `settings.js`, `setup.js`, `internet.js` (the internet setup), `admin-link.js` (opens the admin area), `store.js` (WebSocket state), `shell.js` (what the shell offers pages), `types.js` (JSDoc types of `api.py`), `manager.css` |
| `cli.py` | The `tgame` command |

**Rebuilding.** `Manager.build()` calls `build_system()` and keeps the result, or `None` plus the `ConfigError` text if the configuration is invalid. Each build has a **new bus**, so the manager re-subscribes its observers on every build (`Manager.observe()` lets others, like the dev console, do the same). `start_system()` rebuilds only when no service is running; `restart_system(reason)` stops, rebuilds and starts. It and `stop_system(reason)` log what asked for it before the first service stops, so every caller has to say. Starting a single service reuses the current build, because services take their settings in their constructor. An `asyncio.Lock` serializes these operations, so two clicks can't interleave a stop and a start.

**What the UI receives.** One WebSocket (`/ws`) per open browser tab (the app shell connects once; switching pages keeps it). Every message is a model from `tg_manager.api`, a frozen Pydantic model told apart by `type` (`UiMessage`, a discriminated union). On connect it gets a `History` (`{"type": "history", "entries": [...]}`: the last `history_size` messages and log lines, a `deque`) and a `StateSnapshot`. Then live updates:

| `type` | Model | Sent when | Content |
|--------|-------|-----------|---------|
| `state` | `StateSnapshot` | Build, `ServiceStateChanged`, `ConnectionStateChanged`, `ScenarioChanged`, `StageChanged`, `OverlayPagesChanged`, prompts, settings saved | `system` (`built`, `config_error`, `config_changed`), `services` (`name`, `state`, `error`, `connections`: the last `ConnectionStateChanged` per target while the service runs), `scenario` (`name`, `actions`), `prompts` (`key`, `service`, `text`, `url`), `overlays` (`key`, `title`, `url`, `pages`, `stage`; the general one first, with `key` `null`), `stages` (`stage`, `running`, `waiting`) |
| `message` | `MessageEntry` | Any bus message | `kind` (`event`/`command`), `name` (class name), `time`, `data` (`model_dump(mode="json")` without id and timestamp) |
| `log` | `LogEntry` | Any log record of level INFO or above | `time`, `level`, `logger`, `text`, `fields` |

`Manager.emit()` takes these models (a snapshot is sent, messages and log lines are also kept for the history), so pyright checks every payload. The browser side documents the same shapes as JSDoc types in `web/static/types.js`.

Each page has its own `asyncio.Queue` (`Manager.listen()`); `Manager.emit()` puts updates into all of them without waiting, and a page whose queue is full misses updates instead of slowing down the bus. The WebSocket handler waits for whichever comes first, a queued update or the page disconnecting (only reading notices a disconnect). `UiLogHandler` may be called from other threads (feature storage, stdin reader), so it hands records to the event loop with `call_soon_threadsafe`.

**HTTP API.** Every route declares its response model (`tg_manager.api`): `GET /api/state` and `POST /api/system/{start,stop,restart}`, `POST /api/services/{name}/{start,stop}`, `POST /api/stages/{stage}/cancel` (`{"show": <id>}`) → `StateSnapshot`; `GET /api/config` → `SectionSummary[]`; `GET /api/config/{section}` → `SectionDetails` (schema, effective value, overrides, secrets, version); `PUT /api/config/{section}` with a `SaveRequest` (`{"value", "version", "replace"}`) → `200` `SaveResult` (the new details plus the changed paths), `422` with field errors, or `409` if the file changed meanwhile. Export and import: `GET /api/config/{section}/export?content=changes|full` and `GET /api/config/export` (all sections) answer with a TOML download; `POST /api/config/{section}/import` with an `ImportRequest` (`{"text", "mode"}`) → `ImportResult` (the merged `value` for the form, `replace`, `changed`, `warnings`; nothing written) or `422`; `POST /api/config/import` with an `ImportAllRequest` (`apply: false` → per-section changes, `apply: true` with the preview's `versions` → saved together, `409` if a section changed since) → `ImportAllResult`.

**Errors** always have one shape, `ApiError`: `{"detail": "...", "errors": [{"path": [...], "message": "..."}]}` (`errors` is empty unless problems have a place). Routes raise `ApiProblem(status, detail, errors)`; `errors.py` turns it, FastAPI's `HTTPException` and request validation errors into that shape. Paths under `/api/` that match no route are a JSON `404`, not the shell.

**Saving settings** (`ConfigEditor`):

1. `view()` validates the merged layers with the section's model and dumps them as JSON (`SecretStr` comes out masked). It lists *overrides* (leaf paths set in the local file or by environment variables), *secrets* (paths of `SecretStr` fields) and a *version* (hash of the file and local file).
2. `save()` compares the edited value with the current view (`diff()`: tables key by key, lists as a whole) and refuses changes to overridden or secret paths.
3. It applies the changes to the file with **tomlkit**, a TOML library that keeps comments and formatting (the stdlib `tomllib` can only read). Setting `None` deletes a key. Lists and new tables are written in their minimal form (`model_dump(exclude_defaults=True)`), which is safe because lists replace lower layers entirely and a table is only written whole when its key is new.
4. It validates the merged result with the section model (errors with their paths go back to the form), then copies the config folder to a temporary directory, writes the new file there and runs `build_system()` on it, which catches errors between sections.
5. Only then it replaces the real file (write to a temporary file, then `replace`, so nothing ever reads half a file).

In the page, `settings.js` keeps the form's value in state (the [schema form](#the-schema-form) is a controlled component) and enables *Save* and *Revert* only while that value, as JSON, differs from the loaded one. Changing a field back makes the form clean again. Leaving the page with unsaved changes asks first: links inside the app through the shell's leave guard, reloads and closing the tab through `beforeunload`.

**Protection.** The API changes files and stops services, so the app uses the shared hardening of all web servers ([Web servers](#web-servers-tg_runtimewebserver)): the `X-Tgame` header on changes, same-origin WebSockets and trusted Host names.

**Guided setup.** `/setup` (`setup.js`) works with `/api/setup` (`web/setup.py`, `tg_manager.setup`): `GET /api/setup` → `SetupDetails` (the settings it shows); `PUT /api/setup/obs` tests a connection, saves it and answers with the scenes; `GET /api/setup/obs/scenes`; `POST /api/setup/obs/overlay` adds the Browser Source of the general overlay or of the feature overlay `overlay`; `PUT /api/setup/{scenes,fallback,twitch}`; `POST /api/setup/twitch/change-account`, `/test-cue` and `/finish`. Whether a step is done is computed in the browser from the `StateSnapshot` (connections, `account`, `overlays`, `scenario`) and never stored, so it survives reloads and restarts and stays true later. Saves go through `ConfigEditor.save_values`: single values, checked with the whole system like any save; secrets go into the local file, and a value the local file sets is changed there. The jobs in OBS (`tg_obs_gateway.assistant`) open a short connection of their own, so settings can be tried before they are saved. **Adding a step** = one entry in `STEPS` with a component and a `done(props)` function.

**Feature setups and the admin area.** The manager keeps the last `FeatureSetupReported` of each feature and shows them as `feature_setups` in the `StateSnapshot`, until the game stops or the system is rebuilt. `POST /api/admin-link` with `{"feature": <key or null>}` → `AdminLink` (`url`), a [one-time link](#game-host-tg_gamegamehost-name-game) to that feature's setup, or without a feature to the start of the admin area. It answers `409` if the feature has no setup or the player page isn't running. The page (`admin-link.js`) opens the tab before asking for the link, because browsers only allow new tabs directly on a click.

**Internet setup.** `/setup/internet` (`internet.js`) uses the same `Wizard` (the kit's `wizard.js`) and `GET /api/setup` (`internet`: address, port, `dev_login`, `admin_from_internet`). `PUT /api/setup/internet` saves the address as `public_url` with `login = "redirect"`, `DELETE` removes it and goes back to the code login. `POST /api/setup/internet/check` opens `<public_url>/api/reach` from the manager and compares `run` with the running player page; each way to fail is an `outcome` the page explains. Twitch doesn't tell in advance whether a redirect URL is registered, so only a real login proves it: `PlayerLoggedIn` → `internet_login` in the `StateSnapshot`, forgotten when the system is rebuilt.

**App shell and page registry.** The server answers every page path with `index.html`, which loads `app.js`. The shell renders the header (system status, Start/Stop/Restart, connection dot), the banners (operator prompts, config error, "restart to apply", failed actions) and the page that `pages.js` registers for the path: `{ path, title, component }` (with `parent`, it isn't in the header, which highlights the parent). Links to registered paths switch pages without loading the page again (`history.pushState`), and the back button works. All pages share one WebSocket state (`store.js`, read with `useStore()`), so the event log survives a page switch. Pages use the shell through `useShell()`: `act(method, url)` (call a system endpoint, show the returned snapshot, show failures as a banner), `flash(text)`, `navigate(path)` and `useLeaveGuard(dirty, question)`. **Adding a page** = one module exporting a component, plus one entry in `pages.js`; nothing on the server.

## Logging

Plain stdlib `logging`, plus **fields**: key/value pairs next to the message, so lines can be filtered by service, action, viewer or redemption (`tg_runtime.logs`).

- **Log context.** `log_context(**fields)` is a context manager that adds fields to a [`ContextVar`](https://docs.python.org/3/library/contextvars.html) for the duration of a `with` block; `bind_log_context(**fields)` adds them for the rest of the current task. A `ContextVar` follows the code across `await`s, and each asyncio task starts with a *copy* of its creator's context, so fields set in a task don't leak into others. The supervisor binds `service`, the game host wraps action handlers in `action`/`viewer`/`redemption`, the Twitch gateway adds `redemption`, and `ConnectionMonitor` adds `target`.
- **Per call.** `logger.info("...", extra=log_fields(key=value))` adds fields to one line.
- **Formatting.** `ContextFilter` (attached to every handler) copies the context onto each record when it is logged. `ConsoleFormatter` appends `key=value` to the usual line; `JsonFormatter` writes `{"time", "level", "logger", "message", "fields", "exception"}` per line. `None` values are left out.
- **Handlers** (set up by the manager, `tg_manager.logs`): the console (`level`, or DEBUG with `-v`), a `RotatingFileHandler` with `JsonFormatter` (`[log]` in `manager.toml`), and `UiLogHandler` (INFO and up, with `fields`).

Messages stay readable sentences with `%s` placeholders; fields are for what you'd filter on.

## Startup sequence (`tgame run`)

1. Log to the console (`logs.setup_console`), load `manager.toml` (`ManagerSettings`; invalid: print the error, exit code 2), then apply its `[log]` settings: console level and log file (`logs.apply_settings`).
2. Create the `Manager`: discover the installed features and list the config sections.
3. `asyncio.run(...)`:
   1. Add the `UiLogHandler` to the root logger.
   2. Bind the UI port and start uvicorn (`WebServer.running()`). Port taken: `OSError`, exit code 1.
   3. `manager.start_system()` (or only `manager.build()` with `autostart = false`), which calls `build_system()` (below). A `ConfigError` is logged and shown in the UI; the manager keeps running.
   4. Wait forever (or run the dev console).
4. Ctrl+C (also during step 3), `quit` or an error: `manager.stop_system(reason)` logs the reason and stops the services (`supervisor.stop_all()`), then the UI server shuts down.

`build_system(config_dir)`:

1. Load `app.toml` (`AppSettings`: enabled features, `storage.data_dir`).
2. Take the installed features: `discover_features()` finds them through the `tgame.features` entry point group (the manager does this once and passes them in).
3. `load_features()` loads the enabled ones in order. An enabled but uninstalled feature is a `ConfigError`.
4. Build the `ScenarioTable` from `scenarios.toml` and the enabled actions.
5. Load `web.toml`; if the player page is enabled, create a `PlayerWeb` with the Twitch app's client id and endpoints from `twitch.toml`.
6. Create the `InMemoryBus` and `Supervisor`, and add `GameHost` (with the `PlayerWeb`), `OverlayService` (with `overlay.toml` settings) and, if enabled, `ObsGateway` (with `obs.toml` settings) and `TwitchGateway` (with `twitch.toml` settings), in that order. Nothing is started: no port, connection or database is opened, which is why the settings editor can use it as a check.

`tgame check` only runs `build_system()` and prints a summary (exit code 2 on a `ConfigError`).

`tgame sandbox` (`tg_manager.sandbox`) does the same with a prepared configuration: `prepare_sandbox()` copies the config folder without `*.local.toml` into a temporary folder and adds the features' demo data (`FeatureDefinition.demo`) or copies of their databases (SQLite's backup API, read-only, so the game may be running). What must not change (ports, `127.0.0.1`, data folder, OBS and Twitch off, dev login) is passed as `environ`, the layer that wins over every file, so neither the settings page nor a restart can undo it. The process's own `TGAME_*` variables aren't used. `Manager(sandbox=True)` also makes the guided setup refuse the steps that talk to OBS or Twitch.

## Testing

- `uv run pytest -n auto` runs all tests under `packages/`, `services/` and `features/`, and those of the Python scripts in `.github/scripts/`. Each package keeps its tests in its own `tests/` folder.
- **In parallel:** `-n auto` ([pytest-xdist](https://pytest-xdist.readthedocs.io/)) starts one process per core, at most 8. A test file is never divided between them, because Playwright is started per module, so the longest file decides how long a run takes: put slow tests into a file of their own. For a single file, leave `-n auto` out: starting the processes takes longer than most files, and `-s` shows no output with it.
- **Tests must not get in each other's way:** use `tmp_path` for files and port `0` for servers. A server that comes back at the same address takes the fixture `own_port`: a port the system doesn't normally give to anybody else. Time limits only guard against hangs, so make them generous ([decision #90](../decisions.md)).
- Async tests are plain `async def test_...` functions (pytest-asyncio in auto mode).
- `test_service.py` in the overlay starts the real uvicorn server, because FastAPI's `TestClient` bypasses uvicorn and would miss server-level problems.
- `services/manager/tests/test_manager.py` does the same for the manager UI, using `httpx2` for HTTP and `websockets` as the page's WebSocket; WebSocket messages are validated against `UiMessage`. `test_config_editor.py` saves into temporary config folders, including a round trip through every real section, and checks that every settings model (and every model nested in one) has `extra="forbid"`, so a config key nothing reads is an error.
- **Browser tests** (`@pytest.mark.browser`) drive the real pages in Chromium with [Playwright](https://playwright.dev/python/). They need Chromium once: `uv run playwright install chromium`; without it they are skipped with that hint, except on CI (the `CI` environment variable is set), where they fail.
- **Shared fixtures** are in the [`conftest.py`](../../conftest.py) at the top of the repository. pytest finds them for every test, so nobody imports them, and features can use the real services without importing one ([decision #211](../decisions.md)). It isn't part of any package, so it never ships with the game. The types are in `tg_runtime.testing`:

  | Fixture | Gives |
  |---------|-------|
  | `page` | A page in Chromium, without cookies from other tests |
  | `show_overlay` | `show_overlay(loaded_feature)` starts the overlay service alone, with the feature's cues → `RunningOverlay` (`url`, `bus`, `loop`) |
  | `own_port` | A free port for a server that goes away and comes back at the same address |
  | `start_system` | `start_system({"<feature>": "<text of its config file>"})` starts a whole system with the manager on free ports, with its own config and data folders → `RunningSystem` (`manager_url`, `player_url`, `overlay_url`, `config`, `data`, `trigger()`) |

  Playwright's sync API runs its own event loop while started, which pytest-asyncio can't share. So it is started per test module instead of using the `pytest-playwright` plugin's session-wide fixtures, and the browser tests of a module always run last, after its async tests.
- **Where a test belongs:** what is about a feature is in that feature's `tests/`, also when it needs the overlay or a whole system (e.g. `features/cards/tests/system/`). `services/manager/tests/` tests the infrastructure: `test_browser.py` the dashboard, page switching, the settings form, the guided setup and the player page's login; `test_live_cues_page.py` live cues on the overlay page.
- **The manager's tests don't see the installed features**, so they pass whatever features there are. A fixture in their `conftest.py` replaces the entry points with one small feature, the *toys* (its files are in `services/manager/tests/toys/`). Tests that check the features really installed, such as whether the shipped configuration is valid, are marked with `@pytest.mark.installed_features`; `test_docs.py` and `test_boundaries.py` look them up when they are imported.
- `services/manager/tests/test_docs.py` checks that the documentation covers all settings and features, and that its links and tables work; `test_boundaries.py` that every feature is under the import-linter contracts, that infrastructure names no feature, that Python names no assets or colours, and that the player pages use only the [theme's colours](writing-features.md#looks-stay-out-of-code); `test_dependencies.py` that the `pyproject.toml` of every package lists exactly the packages its code in `src/` imports. Tests don't count: they may use the workspace's dev tools and whatever the other packages install. Exceptions are named there with their reason: dependencies needed without an import (`NEEDED_WITHOUT_IMPORT`) and packages imported under another name (`IMPORT_NAMES`).
- Reconnect tests run fake servers (`websockets.serve`) that go away and come back on the same port; the Twitch fake can go `offline` (every HTTP request raises `httpx2.ConnectError`).
- `uv run lint-imports` checks the import rules (see [Packages](#packages-and-allowed-dependencies)).
- CI runs all of these on every pull request, on Ubuntu and Windows: see [Continuous integration](workflow.md#continuous-integration).
