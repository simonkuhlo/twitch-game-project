# MVP plan

Status: agreed 2026-12-18. Source idea: [future/twitch-game-brainstorming.md](future/twitch-game-brainstorming.md).

## Goal of the MVP

A streamer on a partnered channel switches OBS scenes, and the game follows:

1. When the OBS scene that maps to the **Looter** scenario is active, the "Open chest" channel point reward is enabled. On any other scene it is disabled.
2. A viewer redeems "Open chest" and gets a random item from a weighted pool. The item is stored in their inventory.
3. The stream overlay (an OBS Browser Source) briefly shows "*viewer* found *item*". The redemption is marked fulfilled, or refunded if something failed.
4. `!inventory` in chat makes the bot reply with the viewer's items.
5. A manager web UI starts and stops the system and its services, and shows the active scenario and recent events.

Out of scope: Twitch extension UI ("Twitch 2"), bits, the boss fight and duel scenarios, packaging for non-technical streamers.

## Design principles

1. **Configuration over code.** Anything a streamer might want to tune (reward names and costs, cooldowns, item pools, scene mappings, texts, timings) lives in structured, validated settings, not in code.
2. **Presentation is swappable.** Animations, images, sounds and overlay templates are assets referenced by key. Replacing one means changing a file or a config entry, never Python code.
3. **Features are self-contained.** A scenario's game logic, actions, settings schema, overlay templates and default assets live together in one feature package. Adding, changing or removing a feature touches that package and the config, and nothing else.
4. **Infrastructure is feature-agnostic.** Gateways, overlay, game host and manager never mention a specific feature. They work on generic concepts (actions, triggers, cues, scenarios) that features declare.
5. **Settings are typed.** Every settings block is a Pydantic model, so config errors fail loudly at startup with a clear message, and the manager can generate its settings UI from the models.

The test for all of this: **adding a new action or scenario should need a new folder under `features/` plus config, and zero edits anywhere else.**

## Architecture

```
 Twitch ──EventSub WS──► twitch_gateway ─┐            ┌─► overlay (web page → OBS Browser Source)
                         ▲  (rewards on/off)          │
 OBS ───obs-websocket──► obs_gateway ────┼──► BUS ◄───┼─► game (rules + SQLite)
                                         │            │
                           manager ──────┘            └─► (later: boss, duel scenarios)
                     (admin web UI, starts/stops services)
```

- **Services talk only through the bus**, using messages defined in `tg_contracts`. A service never imports another service.
- **Gateways translate and contain no logic.** Outside events become our generic events (`SceneChanged`, `ActionTriggered`), and our generic messages go back out (`ScenarioChanged`, `CompleteRedemption`). The Twitch gateway has never heard of chests.
- **The game service is a feature host.** It loads the enabled features, decides which scenario is active, routes triggered actions to the feature that declared them, and provides storage (SQLite) to features.
- **The overlay** is a small web server that plays *cues*. A feature publishes e.g. `PlayCue("looter.item_found", data)`. The overlay looks the cue up in config to find its template and assets, and pushes it over a WebSocket to the page OBS shows as a Browser Source. OBS itself is only *read* (active scene), not remote-controlled for visuals.
- **The manager** hosts the process: it owns the bus, starts/stops services and serves the admin UI.

### Features, actions and scenarios

| Concept | Defined in | What it is | Example |
|---------|-----------|------------|---------|
| **Feature** | code: `features/<name>/` | A package that declares actions, its settings model, cues and default assets, and registers handlers | `looter` |
| **Action** | code (declared by a feature) + config (its triggers) | Something a viewer can do, with one handler. Triggers are declared in config: a channel point reward, a chat command, later bits | `looter.open_chest`, `looter.show_inventory` |
| **Cue** | config + asset files | A named piece of overlay presentation: template + assets + timing | `looter.item_found` |
| **Scenario** | config only | Which OBS scenes activate it and which actions are available while it is active | `lobby`: scenes `["Just Chatting"]`, actions `["looter.*"]` |

How a redemption flows: the game host publishes the active scenario with the triggers of its actions (`ScenarioChanged`). The Twitch gateway creates or enables matching rewards and disables the rest. A redemption comes back as `ActionTriggered("looter.open_chest", viewer, ...)`. The game host calls the looter feature's handler, which publishes `PlayCue(...)` and asks for the redemption to be completed.

Features are discovered through Python **entry points** (group `tgame.features`), so a feature package only has to exist in the workspace and be enabled in config. Features may import `tg_contracts` and `tg_runtime`, never services or other features.

### Configuration and assets

- **Format:** TOML files in `config/`, loaded by a small loader in `tg_runtime.settings` and validated with Pydantic. Layers, lowest to highest priority: defaults shipped inside each feature/service, then `config/*.toml`, then environment variables (`TGAME_...`).
- **Files:** `config/app.toml` (services, enabled features), `config/scenarios.toml`, `config/features/<feature>.toml`, `config/overlay.toml` (cue → template/assets).
- **Assets:** each feature ships default assets and templates. A top-level `assets/` folder overrides them by matching path, so swapping an animation means dropping in a file.
- **Secrets and runtime data** (Twitch tokens, the SQLite database) live in `data/`, which is git-ignored. They never go into config files.

### Message conventions

- `Event`: something that happened, named in past tense (`ChestOpened`). Any number of subscribers, publisher doesn't care who listens.
- `Command`: a request for one service to do something, named imperatively (`SetRewardEnabled`). Exactly one service is expected to handle it.
- Messages are immutable Pydantic models, so they can be serialized to JSON if the bus ever goes over the network.

## Decision log

| # | Decision | Why |
|---|----------|-----|
| 1 | Python 3.14, strict typing (pyright `strict`, Pydantic models, `Protocol`s, PEP 695 generics) | Most familiar language; types act as documentation and catch contract drift between services. 3.14 rather than 3.15 for wider wheel availability. |
| 2 | Monorepo as a `uv` workspace: one package per service, plus shared packages | Clean boundaries, one lock file, one command to test everything. |
| 3 | In-memory event bus behind an `EventBus` protocol, possibly forever | Single process is simpler to run and package. The protocol keeps the door open for NATS/Redis later without touching services. |
| 4 | Services are in-process components with an explicit `start`/`stop` lifecycle, supervised by the manager | Satisfies "manager can start and stop the system" without needing multiple OS processes. |
| 5 | Channel points as the main input (channel is partnered), chat commands as secondary | Matches the design. Only rewards created by our own Twitch client ID can be enabled/disabled and fulfilled by us, so the app creates its own rewards. |
| 6 | Twitch EventSub over WebSocket | No public URL or webhook server needed for a local app. Library choice revised in #23. |
| 7 | OBS via obs-websocket v5 (built into OBS 28+) | Only needed to read scene changes. Library choice revised in #19. |
| 8 | Overlay as plain HTML/JS served by FastAPI | No frontend framework to learn for the MVP. |
| 9 | Tooling: ruff (lint + format), pyright strict, pytest + pytest-asyncio | Fast feedback, consistent style. |
| 10 | Each milestone is built by Claude and explained afterwards | Learning project: understanding comes from walkthroughs of working code. |
| 11 | Configuration-driven, feature-modular design (see Design principles) | Features can be added, changed and removed without touching infrastructure; streamers can customize without code. |
| 12 | Scenarios are pure config; actions and their handlers live in feature packages | Recombining actions into scenarios needs no code. |
| 13 | Feature discovery via entry points, enabled in config | Adding a package is enough to make it available; nothing central lists features in code. |
| 14 | TOML + Pydantic, layered defaults → files → env vars, with a small own loader | TOML is readable and in the stdlib; Pydantic gives validation and a schema for the manager UI. `pydantic-settings` was dropped in M1: per-feature sections with shipped defaults were simpler to express in ~100 lines of our own code. |
| 16 | Services implement a single `async run()` that runs until cancelled; the `Supervisor` runs each as an asyncio task | Setup and cleanup sit together in one function (`try`/`finally`); a crash ends the task and is reported as `failed`. |
| 17 | The manager is the composition root: it is the only package that imports services | Something has to wire the system together; keeping it in one place keeps every other package independent. |
| 18 | Installing a feature = one line in the root `pyproject.toml` (plus its `[tool.uv.sources]` entry); enabling it = `config/app.toml` | uv only installs workspace members that something depends on. This is the single central registration point. |
| 19 | Own minimal obs-websocket client (~100 lines on `websockets`) instead of `obsws-python` | `obsws-python` is synchronous with callback threads, which doesn't fit our asyncio services. We need only the handshake, one event and one request, and the protocol is small and well documented, so implementing it is also a good way to learn it. |
| 20 | `ScenarioChanged` **event** instead of a `SyncTriggers` command; `...Requested` events for current state | Several gateways may react to a scenario change, which suits an event better than a single-handler command. Services that start later ask for the current state, so the start order doesn't matter. |
| 21 | `<section>.local.toml` config layer (git-ignored) between config file and env vars | Secrets (OBS password, later Twitch credentials) and machine-specific values without environment variables or committing them. |
| 22 | Scenario action patterns that match nothing are a warning, not an error | Disabling a feature shouldn't force edits to `scenarios.toml`. Real conflicts (a scene in two scenarios, an unknown fallback) remain errors. |
| 23 | Own minimal Twitch client (`httpx2` + `websockets`) instead of `twitchAPI` | Same reasoning as #19: we need only Device Code Flow, a handful of Helix calls and the EventSub WebSocket protocol. Our own code fits our asyncio services and pyright strict, lets every endpoint be pointed at the Twitch CLI or test fakes, and avoids pulling in aiohttp. `httpx2` was already in the lock file. |
| 24 | Device Code Flow with a public client; token in `data/twitch-token.json` | No client secret to protect and no local redirect server. The streamer confirms a code once; refresh keeps it alive. |
| 25 | Rewards are matched by title, disabled rather than deleted, and all disabled when the gateway stops | Title is what the config defines; Twitch keeps no other link back to our triggers. Disabling keeps redemption history and avoids redemptions piling up while the game isn't running. |
| 26 | Twitch gateway is off by default (`enabled = false`), turned on in `twitch.local.toml` | A fresh checkout runs without a Twitch app; the client ID belongs to the streamer's machine. |
| 27 | No currency in the MVP; chests give items only | Smallest useful loop. A currency can come later as an extension or its own feature. |
| 28 | Feature storage: one SQLite file per feature (`data/<key>.sqlite3`), accessed through `FeatureStorage.run(fn)` on a dedicated worker thread, schema via append-only migrations tracked in `PRAGMA user_version` | A file per feature gives isolation without any naming rules, and removing a feature removes one file. Stdlib `sqlite3` plus one thread keeps the event loop free without another dependency (`aiosqlite`). Plain functions on a connection keep SQL visible instead of hiding it behind an ORM. |
| 29 | Two-step roll: rarity by weight, then item within it by weight; items are a TOML list with stable `id`s | Streamers think in rarities ("1 % legendary"). A list replaces the default as a whole, so default items can be removed (a table would only ever merge). Inventories store the `id`, so items can be renamed. |
| 30 | `tgame` (= `tgame run`) starts the manager, which builds and runs the system; the manager is not a supervised service and outlives the system. Starting the whole system re-reads the config (a new `System` with a new bus); starting one service reuses the current build. An invalid system config keeps the manager running and shows the error; only an invalid `manager.toml` exits | One entry point for streamers, and the UI stays reachable to fix a broken config. Services take their settings in their constructor, so applying new settings means rebuilding, which is cheap and keeps services free of reload logic. |
| 31 | Settings UI saves only changed values into `config/<section>.toml` with tomlkit; values from `*.local.toml`/env vars and `SecretStr` fields are read-only in the UI; the edit is validated per section and by building the whole system from a temporary copy before writing; changes apply on an explicit restart (banner button), not automatically | Keeps the committed files minimal and their comments intact, never writes secrets into a tracked file, and never leaves an unstartable config behind. A restart interrupts the stream's rewards, so the streamer decides when (chosen by the user). |
| 32 | Settings form generated in the browser from Pydantic's JSON schema (`model_json_schema()`), field docstrings as help texts (`use_attribute_docstrings`); unknown schema shapes fall back to a JSON text box | Meets "a new feature's settings appear without manager changes" with no per-feature UI code and no frontend framework (decision #8). |
| 33 | Generic `OperatorPromptRaised`/`OperatorPromptCleared` events for things the streamer must do (first use: the Twitch device code) | The manager shows them without knowing about Twitch (infrastructure stays feature- and platform-agnostic); other services can use the same mechanism later. |
| 34 | Manager UI hardening: localhost by default, custom `X-Tgame` header on mutating requests, WebSocket `Origin` check, trusted Host names | The UI can stop the stream's services and write files; any web page in the streamer's browser could otherwise send requests to `127.0.0.1`. |
| 35 | One WebSocket per page carrying state snapshots, bus messages and log lines, with a history buffer for late joiners; per-page bounded queues that drop rather than block | A slow or frozen browser tab must never slow down the bus. Snapshots (instead of diffs) keep the page logic trivial. |
| 36 | Reconnects use exponential backoff with jitter (`Backoff`, `ConnectionMonitor` in `tg_runtime`) and publish a generic `ConnectionStateChanged`; only errors a retry can't cure (wrong password, revoked login, 4xx) fail a service | One implementation for all gateways; the manager shows connection state without knowing OBS or Twitch. Backoff avoids hammering a recovering server while still reconnecting quickly after short blips. |
| 37 | Exactly-once redemptions via a ledger in the Twitch gateway (`data/twitch.sqlite3`, states triggered → owed → done / ignored), claimed with one atomic `INSERT ... ON CONFLICT DO NOTHING`; owed outcomes and missed redemptions are handled after every (re)connect; what to do with missed ones is the `pending_redemptions` setting (`process`, `refund`, `ignore`; chosen by the user); a redemption interrupted mid-handling is never re-run | Redemptions are a Twitch concept, so the gateway owns them and the game host stays simple. EventSub doesn't replay missed events, so the queue is the source of truth after an outage. Running a half-finished action again could grant an item twice; leaving it for the streamer is the safe side. |
| 38 | Structured logging with the stdlib only: fields from a `ContextVar` log context plus `extra`, `key=value` on the console, JSON lines in a rotating file (`data/logs/`); no structlog (chosen by the user) | No new dependency or second logging API; every existing `logger.info(...)` keeps working. `contextvars` already follow asyncio tasks, which gives per-service and per-action fields for free. |
| 39 | The bus runs each handler in a copy of its subscriber's context, captured at `subscribe()` | Otherwise a handler inherits the publisher's context, and its log lines would name the wrong service. |
| 40 | Import rules enforced by import-linter contracts (layers + forbidden + independence) in the root `pyproject.toml`, features listed by name, a test checks every installed feature is listed | import-linter's wildcards can't match `tg_feature_*` (a wildcard replaces a whole module name), and the root `pyproject.toml` already needs one entry per feature. The test turns forgetting into a failing build instead of a silent gap. |
| 15 | Overlay plays named cues resolved through config, assets overridable by path | Presentation can be swapped without code changes. |
| 77 | *(M12)* **Shared web plumbing** in `tg_runtime.webserver`: one hardening helper (trusted Host names, `X-Tgame` header on changes, `no-cache` for static files), one WebSocket `Origin` check and one embedded uvicorn server, used by the manager, the player page **and the overlay**, which gains the Host and Origin checks (chosen by the user) | Three copies of security code drift apart. The overlay is read-only, but the same rules cost nothing and OBS loads it from its own origin |
| 78 | *(M12)* **One frontend kit** for the manager and the player page: vendored Preact + htm, `api()`/`ApiError`, `useSocket`, small components **and the schema form**, shipped as package data of `tg_runtime` and served at `/static/common/` by both servers; `/static/player.js` re-exports it, so feature pages keep working (form location chosen by the user) | One stack instead of two (classic scripts vs. ES modules), still no build step or Node (#58). Features' admin tools on the player page can reuse the form |
| 79 | *(M12)* The manager UI is **one app shell with a client-side page registry** (`{ path, title, component }`); the server answers every page path with the shell. The manager API and WebSocket are **typed** (Pydantic response models, WebSocket messages as a discriminated union on `type`), errors have one shape: `{"detail": ..., "errors": [...]}` | Adding a page is one module plus one registry entry; pyright catches drift between server and payloads |
| 80 | *(M12)* **No feature pages in the manager** (issue #76 closed): features contribute admin pages to the player page's admin area (#75); manager pages are core only (chosen by the user) | A second, unused contribution path would only add complexity; config stays the manager's through the bus (#76) |
| 81 | *(M12)* **Browser smoke tests** with Playwright run in every `uv run pytest` and are skipped with a clear message while Chromium isn't installed (`uv run playwright install chromium`) (chosen by the user). Plain `playwright` with our own fixtures, started per test module, instead of the `pytest-playwright` plugin | The pages and the form had no tests; opt-in tests would be forgotten. Playwright's sync API keeps an event loop running while started; the plugin keeps it for the whole session, which breaks every async test after it |

## Repository layout

```
pyproject.toml            workspace root, dev tools and their config
packages/                 shared libraries, no feature knowledge
  contracts/  tg_contracts   message base types and generic messages (actions, triggers, cues, scenes)
  runtime/    tg_runtime     bus, service lifecycle, settings loading, feature API + registry
services/                 infrastructure, no feature knowledge (from milestone 1)
  game/  overlay/  obs_gateway/  twitch_gateway/
  manager/                   composition root and the `tgame` command (UI in M5)
features/                 one package per feature, self-contained
  looter/                    actions, handlers, settings model, default config, cue templates, assets
config/                   the streamer-editable configuration (TOML)
assets/                   optional overrides for feature assets
data/                     git-ignored: database, tokens
docs/
```

## Milestones

Each milestone ends with something that runs.

**Progress is tracked on GitHub:** each milestone below is a [GitHub milestone](https://github.com/simonkuhlo/twitch-game-project/milestones) with one issue per task. Each milestone is delivered as one pull request that closes its issues. This document holds design and decisions, not status.

| # | Milestone | Done when |
|---|-----------|-----------|
| 0 | **Skeleton**: git, uv workspace, tooling, `tg_contracts` base types, `EventBus` + `InMemoryBus` | `uv run pytest`, `uv run ruff check`, `uv run pyright` all pass |
| 1 | **Walking skeleton (no Twitch/OBS)**: `Service` lifecycle + `Supervisor`, settings system, feature API + registry, game host, cue-driven overlay, a looter feature skeleton, a dev script that triggers a fake action | A fake `looter.open_chest` shows up as a cue in the browser, and its text and animation can be changed purely through config/assets |
| 2 | **OBS gateway**: connect to obs-websocket, publish `SceneChanged`; scenarios from config | Switching scenes in OBS changes the active scenario; overlay works as a Browser Source |
| 3 | **Twitch gateway**: auth, EventSub WebSocket, sync rewards from declared triggers, fulfill/refund redemptions. First against Twitch CLI mock events, then the real channel | Redeeming "Open chest" on the real channel reaches the looter feature |
| 4 | **Looter feature**: item pool config, weighted roll, SQLite inventory, `!inventory` action, unit tests | Full MVP flow works end to end |
| 5 | **Manager**: admin web UI, start/stop services and the whole system, live event log, settings UI generated from the settings models | The system is operated entirely from the manager UI |
| 6 | **Hardening**: reconnects, idempotent redemption handling, structured logging, `import-linter` rules enforcing service boundaries | Survives OBS/Twitch disconnects without restart |

Milestones 7–11 (the card game) are planned in [game-plan.md](game-plan.md).

| # | Milestone | Done when |
|---|-----------|-----------|
| 12 | **Web UI foundation**: shared hardened web plumbing, typed manager API, one Preact + htm kit for the manager and the player page, a manager app shell with a page registry, the settings form as components, browser smoke tests (decisions #77–#81) | Adding a manager page is one module plus one registry entry, and the UI is covered by browser tests |

## Twitch setup checklist (before milestone 3)

- Register an application in the Twitch developer console (client ID; the app should be a public client so Device Code Flow works without a client secret).
- Expected user token scopes: `channel:read:redemptions`, `channel:manage:redemptions`, `user:read:chat`, `user:write:chat`.
- Install the Twitch CLI for mock EventSub events.

## Open questions

- Which OBS scene names map to which scenario?
