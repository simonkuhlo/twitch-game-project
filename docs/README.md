# Documentation

This folder documents **what the system does today**. Plans and status are on GitHub (see [How development is organised](dev/workflow.md)); why the system is built this way is in [decisions.md](decisions.md). [future/](future/) keeps the original brainstorming: ideas, not plans (anything planned is an issue).

## For streamers / operators

| Page | What's in it |
|------|--------------|
| [Getting started](guide/getting-started.md) | Install, first run, adding the overlay to OBS |
| [Manager UI](guide/manager.md) | The web page for starting and stopping services, the live event log and the settings editor |
| [Command line](guide/cli.md) | `tgame check`, `run`, `dev`, the dev console and feature commands |
| [Configuration](guide/configuration.md) | Every config file and setting, layering, environment variables, error messages |
| [Overlay](guide/overlay.md) | How cues are shown, writing and overriding templates, assets |
| [Player page](guide/player-page.md) | The page where viewers log in with Twitch and manage their cards; login methods, security |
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
| [Writing a feature](dev/writing-features.md) | Step by step: a new feature package, actions, cues, settings, tests |
| [How development is organised](dev/workflow.md) | Milestones, issues and the GitHub Project (fields, views, filing an issue), decisions, when housekeeping runs |
| [Decisions](decisions.md) | Every architecture, game and process decision with its reason, numbered |
| [Housekeeping](housekeeping/README.md) | The housekeeping session: what it collects, the checklists, the report |

## Implementation status

| Area | Status |
|------|--------|
| Config loading, feature discovery, game host | Implemented (M1) |
| Overlay with cues and asset overrides | Implemented (M1) |
| Dev console for triggering actions | Implemented (M1) |
| OBS scene → scenario switching | Implemented (M2) |
| Twitch channel points and chat commands | Implemented (M3) |
| Item pool, inventory, `!inventory` (looter), feature storage | Implemented (M4); the looter was replaced by the cards feature in M7 |
| Manager web UI: services, live event log, settings editor, single entry point | Implemented (M5) |
| Reconnects with backoff, connection state in the UI, exactly-once redemptions, structured logging (JSON log file), import rules checked by import-linter | Implemented (M6) |
| Cards feature: card catalog, characters, packs with their own rewards, inventory, loadouts with auto-equip, `!inventory` (player-page link), `!loadout`, pack reveal cue; trigger `args`, cue duration per play, `{{#each}}` in templates | Implemented (M7) |
| Player page (localhost/LAN): Twitch login (device code or redirect, plus a dev login), sessions; features contribute pages and API routes (`ctx.web`); cards page with character choice, loadout editor (drag and drop, #83) and collection | Implemented (M8) |
| Combat engine: discrete-event simulation with seeded RNG and a typed timeline, stats and modifiers, weapon states, *Use weapon*, traits built from triggers and effects in config (all six example traits), `combat` settings, `tgame-duel` dev command | Implemented (M9) |
| Duels on stream: `!duel` (named or open), `!accept`, `!decline`, cooldowns and timeouts, fights queued for a pure-CSS overlay replay with configurable speed, results and card consumption stored, `!duelstats`, `!leaderboard`; background tasks for features (`ctx.spawn`) | Implemented (M10) |
| Admin area on the player page (`/admin`): broadcaster (`BroadcasterIdentified`) and `admins` from `web.toml` are admins; search players across features; features contribute admin routes, a panel and a player finder (`ctx.admin`); cards panel edits collection, packs, character, loadouts and duels | Implemented (M11, #42, #62) |
| Web UI foundation: shared hardened web plumbing for all three web servers (the overlay gains Host and Origin checks), typed manager API and WebSocket messages with one error shape, one Preact + htm frontend kit for the manager and the player page, manager app shell with a page registry, settings form as components, Playwright browser smoke tests | Implemented (M12, #71–#75, #77; #76 dropped) |
| Characters are cards (#87): `kind = "character"` in the card list, pulled from packs; players play characters they own (and always the default one); only weapons and traits are equipable and have a `size` | Implemented (#87) |
| Duel stats and history on the cards page; admin tool pages (`ctx.admin(tools=...)`): card catalog editor saving through the manager (`ctx.read_settings`/`ctx.save_settings`, `request()` on the bus) and a balancing page with a win-rate matrix; long lists in the manager's settings form get filter, duplicate and live names, and keep union tags when saved | Implemented (M11, #63, #64, #65) |

## Keeping these docs current

Every change to behaviour, configuration, commands or features updates the matching page **in the same pull request**. `services/manager/tests/test_docs.py` fails if a settings field or an installed feature is undocumented.
