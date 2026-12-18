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
- **Gateways translate and contain no logic.** Outside events become our events (`SceneChanged`, `RewardRedeemed`), and our commands go back out (`SetRewardEnabled`, `CompleteRedemption`).
- **The game service owns all state and rules.** It decides which scenario is active and persists data in SQLite.
- **The overlay** is a small web server. It pushes events over a WebSocket to an HTML page that OBS shows as a Browser Source. OBS itself is only *read* (active scene), not remote-controlled for visuals.
- **The manager** hosts the process: it owns the bus, starts/stops services and serves the admin UI.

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
| 6 | Twitch EventSub over WebSocket, library `twitchAPI` | No public URL or webhook server needed for a local app. |
| 7 | OBS via obs-websocket v5 (built into OBS 28+), library `obsws-python` | Only needed to read scene changes. |
| 8 | Overlay as plain HTML/JS served by FastAPI | No frontend framework to learn for the MVP. |
| 9 | Tooling: ruff (lint + format), pyright strict, pytest + pytest-asyncio | Fast feedback, consistent style. |

## Repository layout

```
pyproject.toml            workspace root, dev tools and their config
packages/
  contracts/  tg_contracts   message base types and all event/command schemas
  runtime/    tg_runtime     EventBus protocol, InMemoryBus, (later) Service + Supervisor
services/                  (from milestone 1)
  game/  overlay/  obs_gateway/  twitch_gateway/  manager/
docs/
```

## Milestones

Each milestone ends with something that runs.

| # | Milestone | Done when |
|---|-----------|-----------|
| 0 | **Skeleton**: git, uv workspace, tooling, `tg_contracts` base types, `EventBus` + `InMemoryBus` | `uv run pytest`, `uv run ruff check`, `uv run pyright` all pass |
| 1 | **Walking skeleton (no Twitch/OBS)**: `Service` lifecycle + `Supervisor`, a minimal game and overlay service, a dev script that publishes a fake redemption | A fake redemption shows up as an animation in the browser |
| 2 | **OBS gateway**: connect to obs-websocket, publish `SceneChanged`; game maps scenes to scenarios | Switching scenes in OBS changes the active scenario; overlay works as a Browser Source |
| 3 | **Twitch gateway**: auth, EventSub WebSocket, create/enable/disable the reward, fulfill/refund redemptions. First against Twitch CLI mock events, then the real channel | Redeeming "Open chest" on the real channel reaches the game |
| 4 | **Looter logic**: item pool config, weighted roll, SQLite inventory, `!inventory` command, unit tests | Full MVP flow works end to end |
| 5 | **Manager**: admin web UI, start/stop services and the whole system, live event log, config | The system is operated entirely from the manager UI |
| 6 | **Hardening**: reconnects, idempotent redemption handling, structured logging, `import-linter` rules enforcing service boundaries | Survives OBS/Twitch disconnects without restart |

## Twitch setup checklist (before milestone 3)

- Register an application in the Twitch developer console (client ID; the app should be a public client so Device Code Flow works without a client secret).
- Expected user token scopes: `channel:read:redemptions`, `channel:manage:redemptions`, `user:read:chat`, `user:write:chat`.
- Install the Twitch CLI for mock EventSub events.

## Open questions

- Learning style: should milestones be built and explained, or scaffolded with key parts left as exercises?
- Which OBS scene names map to which scenario?
- Item pool: names, rarities, weights. Is there currency in the MVP?
