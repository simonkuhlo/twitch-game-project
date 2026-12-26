# Documentation

This folder documents **what the system does today**. Plans and status are on GitHub (see [How development is organised](dev/workflow.md)); why the system is built this way is in [decisions.md](decisions.md). [future/](future/) keeps the original brainstorming: ideas, not plans (anything planned is an issue).

## For streamers / operators

| Page | What's in it |
|------|--------------|
| [Getting started](guide/getting-started.md) | Install, first run, adding the overlay to OBS |
| [Manager UI](guide/manager.md) | The guided setup, and the web page for starting and stopping services, the live event log and the settings editor (with export and import) |
| [Command line](guide/cli.md) | `tgame check`, `run`, `dev`, `sandbox` (a harmless second instance), the version, the dev console and feature commands |
| [Configuration](guide/configuration.md) | Every config file and setting, layering, environment variables, error messages |
| [Overlay](guide/overlay.md) | How cues are shown, writing and overriding templates, live cues drawn by scripts, the shared theme, assets |
| [Player page](guide/player-page.md) | The page where viewers log in with Twitch and manage their cards; themes, login methods, security |
| [Player page on the internet](guide/internet.md) | Opening the player page to viewers everywhere with a Cloudflare Tunnel on your own domain, or Tailscale Funnel without one |
| [OBS](guide/obs.md) | Connecting to OBS, mapping scenes to scenarios, troubleshooting |
| [Twitch](guide/twitch.md) | Twitch app setup, login, how rewards are managed, testing with the Twitch CLI |

## Features

Each feature documents itself in its own folder:

| Feature | Docs |
|---------|------|
| `cards` | [features/cards/README.md](../features/cards/README.md) |

## For developers

| Page | What's in it |
|------|--------------|
| [Architecture](dev/architecture.md) | Design principles, concepts (features, actions, cues, scenarios), repository layout, packages and the import rules, bus and messages, services and their lifecycle, reconnecting, the web servers and the shared frontend kit (schema form), logging, the manager (typed API, app shell), startup sequence, testing (browser tests) |
| [Writing a feature](dev/writing-features.md) | Step by step: a new feature package, actions, cues, settings, admin area, guided setup, demo data, tests |
| [Working with the sandbox](dev/sandbox.md) | A second, harmless instance: start it, log in, take screenshots of the main pages |
| [How development is organised](dev/workflow.md) | Goals, tasks, instructions, ideas and bugs (issue forms, bug triage), estimates, the GitHub Project (fields, views, creating a goal, filing an issue), continuous integration (GitHub Actions), Dependabot, releases and versions, the protected `main` branch, decisions, when housekeeping runs |
| [Decisions](decisions.md) | Every architecture, game and process decision with its reason, numbered |
| [Housekeeping](housekeeping/README.md) | The housekeeping session: what it collects, the checklists, the report |

## Implementation status

| Area | What exists |
|------|-------------|
| Core & config | Typed TOML config with layered overrides (`config/` + env vars), feature discovery via entry points, the game host (actions, triggers with args, cues, scenarios), per-feature storage, background tasks for features, structured JSON logging, the `tgame check / run / dev / sandbox / config` CLI and the dev console. `tgame sandbox` runs a harmless second instance with demo data from the features or a copy of the real data. Import rules are enforced by import-linter. |
| Tooling & CI | GitHub Actions runs lint, typing, import rules, the lockfile check and all tests (browser tests included) on Ubuntu and Windows for every pull request; `main` accepts only pull requests with green CI; Dependabot keeps dependencies current. The next release (version and notes) is drafted from the merged pull requests; the game reads its version from the release tag. Every settings model rejects unknown config keys, checked by a test. |
| Overlay | Browser-source overlay that renders cues from feature templates (variables, loops, includes), with per-play duration, live cues drawn by a feature's script (current state for reloaded pages, pausable clock), project-level asset overrides and a shared theme (`--tg-*` tokens, shared with the player page) that a streamer stylesheet can override. Served by a hardened web server (Host/Origin checks). |
| OBS | Connects over obs-websocket v5 and maps scene changes to scenarios, with automatic reconnect and connection state shown in the manager. |
| Twitch | Channel points and chat commands via EventSub, with reward management, exactly-once redemption handling, automatic reconnect and connection state shown in the manager. Can be tested with the Twitch CLI. |
| Manager | Guided setup on the first start (OBS connection and scenes, the overlay as an OBS source, Twitch login, the features' own setups, a test), and an optional one that puts the player page on the internet and checks it. Web UI to start/stop services, watch the live event log, edit settings (with export and import of settings files, per page or all pages) and open the other web UIs, the admin area without a login. Typed API and WebSocket messages, a Preact + htm app shell with a page registry, a schema-driven settings form (filter/duplicate for long lists), and Playwright browser smoke tests. |
| Player page & admin | Viewer login (Twitch device code or one-click redirect, plus a dev login), sessions, an optional public HTTPS address through a tunnel, themes viewers choose from (with a default and seasons), and feature-contributed pages and API routes. An admin area (`/admin`, for the broadcaster and configured admins) with a searchable player list, and feature-contributed player tabs, pages, tools and guided setups. |
| Cards | Collectible card game (weapons and other action cards, passives, consumables, characters, bosses as cards) from packs with rarity rolls, starter cards and per-pack channel-point rewards. A guided setup leads from no cards to an opened pack. Cards and packs come from collections, self-contained folders in `data/` with their images and credits; none ship with the game. Players keep an inventory, choose a character and build loadouts (auto-equip, drag-and-drop editor). A character uses the first of its action cards that is ready. Action cards and characters can have passives. Rarities and single cards can be restricted: trophies that can't be used, and cards players never get. `!duel` or a channel point reward finds an opponent, matching viewers who wait; a deterministic combat simulation decides the duel and the overlay replays it; results, stats and a leaderboard are tracked. Viewers sign up for a boss fight, or join it late, with a channel point reward and fight the boss together in real time, live in the overlay. The streamer sets up the boss with its cards, and optional allies, in the admin area. Admin tools cover player cards/loadouts/duels/boss fights, setup and control of the boss fight, an editor for collections (cards, packs, rarities, credits, images) and the packs' channel point rewards, exporting and importing them as files, a balancing simulator and overlay simulators (pack opening and duel replay previews). |

## Keeping these docs current

Every change to behaviour, configuration, commands or features updates the matching page **in the same pull request**. `services/manager/tests/test_docs.py` fails if a settings field or an installed feature is undocumented, or a link or table is broken.
