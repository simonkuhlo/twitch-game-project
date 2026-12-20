# Game plan: cards, packs, characters, duels

Status: draft, 2026-12-19. Source: the Anytype pages *Tgame core gameplay features* and *Tgame traits* (space *General GameDev*). This page is the implementation roadmap for them; it settles the questions that shape the architecture and lists the smaller open questions per milestone. Like [mvp-plan.md](mvp-plan.md), it holds plans and decisions, not status (that is on GitHub).

## Goal

Viewers collect **cards** by opening **packs** with channel points, build a **loadout** for their **character** in a player web page, and fight other viewers in **duels** that the overlay shows on stream. The existing looter (chests → items) is replaced by pack opening.

Out of scope for this roadmap: the co-op boss fight, mid-fight viewer interventions, player control over combat action order, more combat actions than *Use weapon*, making the player page reachable from the internet, a Twitch Extension.

## Decisions

Numbering continues the [MVP decision log](mvp-plan.md#decision-log).

| # | Decision | Why |
|---|----------|-----|
| 41 | The whole card game is **one feature** (working name `cards`) that replaces `looter`. Inside, it is layered: a pure `domain` package (models, pack roller, combat engine: no IO, no bus, no asyncio), `store` (SQLite), `actions` (Twitch-facing handlers), `web` (player page API) | Cards, packs, inventory, characters and combat can't be removed independently, so they are one unit by the "features are self-contained" rule. No changes to the import rules or the one-database-per-feature decision (#28). The pure core keeps the logic testable and could become its own library if a second, independently removable mode (boss fight) ever needs it |
| 42 | The first combat mode is a **PvP duel** (1v1). Duels give **glory and stats only** (win/loss counters, leaderboard); no cards change hands | Needs no enemy content and has a clear outcome; small screen footprint. Rewards can be added through config later |
| 43 | Combat is **simulated instantly** as a discrete-event simulation on a virtual clock, with a seeded RNG, and returns a **timeline** of events (shot, hit, miss, crit, reload, trait fired, card burned, death). The overlay **replays** the timeline in real time | Deterministic and fully unit-testable; fits the existing one-shot `PlayCue` model; the same engine doubles as a balancing tool (simulate thousands of duels). A real-time driver around the same engine can come with the boss fight |
| 44 | **Traits are composed from building blocks in config.** Code provides a typed vocabulary of triggers (combat start, before/after own attack, on hit, on miss, on crit, on taking damage, on lethal damage, ...), filters (weapon type, action type, ...) and effects (stat modifier add/multiply, stacking modifier, reset, set health, ...); each trait card combines them with values in TOML. New *kinds* of behaviour need code, new cards don't | Configuration over code without an untyped scripting language; every block is a Pydantic model (tagged union), so cards validate at startup and the manager can show a form for them |
| 45 | Effect **durations are seconds of combat time** | Matches the timer-driven engine; "3 rounds" in the trait notes becomes e.g. `duration = 6.0` |
| 46 | **Burn traits are permanently consumed**: when one fires in a duel, one copy is removed from the owner's inventory after the fight (and unequipped if none are left) | Makes burn traits consumables that keep pack opening relevant |
| 47 | Card ownership is stored as **counts per card id**, not as unique card instances | Cards have no per-copy state outside combat (runtime state like loaded ammo exists only inside the simulation), and consumption is a decrement |
| 48 | *(Characters became cards in #87, see 82.)* Characters are **archetypes in config** (base stats + slot groups). A player has **one inventory**, one **active character** (the configured default for new players), and a **loadout per player + character**, so switching characters keeps each setup | Keeps the data model small while allowing several characters |
| 49 | A **player web page** for inventory, character choice and loadout is built early, **reachable on localhost/LAN only** for now, with **Twitch login** for viewers | Chat commands are too clumsy for equipping cards. Exposing the page publicly (tunnel, hosting) is a separate later decision |
| 50 | **Trigger `args`** (M7, issue #46): every trigger may carry a table of texts that is passed through in `ActionTriggered.args`; the Twitch gateway stores them per reward in its ledger. `cards.open_pack` reads `args.pack`, so one action has one reward per pack. Features check args at startup via `ctx.triggers(name)` | Packs are configured by the streamer, actions are declared in code. Args keep "one action, one handler" and need no dynamic actions; storing them in the ledger keeps catch-up after a restart correct |
| 51 | Pack roll: per card, a rarity by the pack's weights, then a card of that rarity among the pack's whitelist (by card `weight`). A rarity with weight > 0 and no eligible card **fails validation** instead of rerolling (chosen by the user) | The configured odds are always the real odds |
| 52 | **Slot groups have a capacity** (`amount`); a card takes up its `size` of it. Loadouts are stored by card and slot group id; entries the current config no longer allows are ignored, not deleted | One simple rule for size; config changes are reversible |
| 53 | **Auto-equip** (setting, default on): new cards go into the first slot group with room that accepts their kind (chosen by the user) | Makes loadouts usable before the player page exists |
| 54 | Cards, characters and packs are **lists with `id`s** in config; rarities stay a table | Lists replace the defaults as a whole, so shipped cards/packs can be removed (a table only merges, like the looter's items in #29) |
| 55 | Pack reveal: **all cards at once in a grid**, split into **pages** shown one after another when a pack has more than `cards_per_page` (chosen by the user). Needs a cue duration per play (issue #60, **moved into M7**: `PlayCue.duration_ms`) and list rendering in templates (`{{#each}}...{{/each}}` in the overlay) | The grid gives a "pack" moment; pages keep large packs readable; both template extensions are generic |
| 56 | The **game host serves the player page** (`config/web.toml`, port 8092) with its own FastAPI server; features contribute through `ctx.web(title, router, pages)`: the router under `/f/<feature>/api/`, pages under `/f/<feature>/`, assets under `/f/<feature>/assets/`. The logged-in viewer reaches routes as the `CurrentViewer` dependency from `tg_runtime` (chosen by the user) | Feature setup already runs in the game host, so routes call feature code directly; no registry hand-over between services or late route mounting. `tg_runtime` depends on FastAPI for the router type. The overlay can still move in later (#42) |
| 57 | **Viewer login: device code flow by default, implicit (redirect) flow as a setting** (`login = "device_code" \| "redirect"`), plus an opt-in **dev login** for testing (chosen by the user). No scopes; the token is checked to belong to our client id, used once for the identity and revoked. Sessions: random cookie token, SHA-256 stored in `data/web.sqlite3` | Twitch allows plain-HTTP redirects only to `localhost`, so a redirect login can't return to a LAN address; the device code flow needs no redirect and no client secret (the app stays a public client). An empty scope list was checked against Twitch and is accepted |
| 58 | Player page frontend: **Preact + htm, vendored** as one ES module (`htm@3.1.1` `preact/standalone.module.js`, checksum-verified), no build step (chosen by the user). The game host serves shared helpers (`/static/player.js`: `api()`, `<Page>`, logins) that feature pages import by URL | Components and hooks for a real UI without Node.js in the toolchain; extends decision #8 instead of replacing it |
| 59 | Player page **bound to 127.0.0.1 by default**, LAN by `host = "0.0.0.0"` with a startup warning; same protections as the manager UI (#34): `X-Tgame` header on changes, Host check, plus an `HttpOnly`, `SameSite=Strict` session cookie (chosen by the user) | The page changes player data; plain HTTP is acceptable at home only |
| 60 | Saving a loadout **replaces the character's whole loadout** and is validated on the server by `loadout_problems` (groups, kinds, capacity, owned copies per character); a broken loadout is refused with every reason, nothing is saved. Copies are counted **per character** | One simple write path; only the active character fights, so a copy may sit in several characters' loadouts |
| 61 | **Hit chance = character accuracy × weapon accuracy** (both percent, with modifiers). Crit chance comes from the character only; weapon-filtered modifiers (e.g. Scoped Weapon's rifle bonus) still apply to it (chosen by the user) | Both stats always matter; filters give weapons their own crit bonuses without a second crit stat |
| 62 | A fight still running after **`combat.time_limit`** (default 60 s) is **always a draw** (chosen by the user) | Simple and predictable; covers fights nobody can win (no weapons) |
| 63 | Effects have a **`target`** (`self`, `enemies`, `all`); the shipped Smoke Bomb uses `enemies` (chosen by the user) | Smoke Bomb's "all players" stays expressible, the card is useful for its owner |
| 64 | **The wait after an action counts modifiers filtered to the weapon just used** (chosen by the user) | A character acts at most once per action rate, so faster cycling alone (Fanning) would do nothing |
| 65 | **Sides of N fighters**, target = first living enemy; everyone's first action comes after one action-rate wait; a seeded **initiative** order breaks ties at the same timestamp, timers (weapon, modifier expiry) before actions; dead fighters don't act; weapons start loaded; reloading → cycling → ready (design doc) | Ready for the boss fight without changing the engine; no side has a built-in advantage; deterministic per seed |
| 66 | Trait vocabulary: triggers `combat_start`, `before_attack`, `after_attack`, `hit`, `miss`, `crit`, `damage_taken`, `lethal_damage`; a rule-level weapon filter; effects `modify` (add/multiply, duration, target, weapon filter, named stacks with `max_stacks`), `reset` (a stack), `set_health`. Modifiers: `(base + adds) × multiplies`, clamped. A burn trait is used up on its first firing; once saved, further `lethal_damage` traits don't fire | The smallest vocabulary that expresses the six example traits; stacks cover Unnamed without a special counter type |
| 67 | The simulate dev command is a **script of the feature package** (`uv run tgame-duel`), not part of the `tgame` CLI | Stays inside the feature folder; needs no generic "feature CLI" extension until a second feature wants one |
| 68 | **Matchmaking: named and open challenges.** `!duel @name` challenges a player, `!duel` anyone; `!accept` / `!decline` answer within `challenge_timeout`; a new challenge replaces the pending one. Pending challenges live in memory (chosen by the user) | Covers "I want to fight Bob" and "anyone up for a fight?" without a separate queue command |
| 69 | Duels are **free chat commands** with a **cooldown** per challenger (chosen by the user) | Low friction; channel points can be added later through triggers |
| 70 | Accepted duels are **simulated, stored and consumed at once**; **replays queue** in the overlay (`max_waiting`, refused beyond); chat posts the result when the replay ends (chosen by the user) | No lost results if the system stops mid-replay; no overlapping replays; no spoilers |
| 71 | **Replay speed is configurable**: `speed` (default 1 = real combat time) and an optional `max_seconds` cap (chosen by the user) | The streamer decides between drama and pace |
| 72 | The replay is **pure CSS** from precomputed steps (`at_ms` per health state and popup) | Overlay templates run no scripts; keeps the overlay generic and the template swappable |
| 73 | *(generic)* **`ctx.spawn`**: background tasks for features, cancelled by the host on shutdown | Handlers are awaited in line, so the replay queue can't wait inside one |
| 74 | Both fighters need **a weapon equipped**; only players who **played before** (opened a pack) can be named | A fight without weapons is always a draw; unknown logins can't be resolved to Twitch ids without the API |
| 75 | The **admin area lives on the player page** (`/admin`), not in the manager: admins are the broadcaster (announced by the Twitch gateway as `BroadcasterIdentified`, remembered in `web.sqlite3`) and the logins in `admins` (`web.toml`); dev logins only by `dev-<name>`. Features contribute an admin router (guarded by the server), a panel module and a player finder via `ctx.admin`. Per-player duel stats are edited by deleting duels, not by offsets. The overlay stays its own service for now; moving it under `/overlay` is #80 (chosen by the user) | One login for players and admins, reachable on the LAN; the manager keeps no player data UI, so #76 is no longer needed for #62. Stats stay consistent with the duel history and the leaderboard |
| 76 | **Admin tool pages** (`ctx.admin(tools=...)`) hold features' pages not about one player: the cards *Balancing* page (all pairs of loadouts, sides alternating, seeded; limited by `balancing.max_duels`) and the *Card catalog* editor. Config stays the **manager's**: features read and save their settings with a request/reply over the bus (`FeatureSettingsRequested`/`SaveFeatureSettings`), checked like the settings page, applied on restart. The manager's generic list editor improves too (both chosen by the user) | No second writer of config files; one editor and one set of checks. The card editor is comfortable for cards, the generic form still covers every feature and the trait rules |
| 82 | **Characters are cards** (#87): `kind = "character"` in the `cards` list, with a rarity and weight like any card, so packs, inventory counts, the collection and the admin tools handle them without a second path. A player may play the characters they own a copy of, and always the `default_character`; a chosen character whose card is gone falls back to the default, but the choice and its loadout are kept. Cards are split into **equipable** (weapons, traits: have `size`, go into slots; an empty slot `kinds` means any equipable kind) and **not equipable** (characters: never in slots, never auto-equipped). Pulling a character doesn't switch to it. Duplicate character copies only count in the collection. No data migration: stored choices of unowned characters simply fall back (chosen by the user) | One catalog and one ownership model; the fallback means old data and admin changes never leave a player without a character |

## How it fits the current architecture

- **Feature `cards`** owns: settings (card catalog, packs, characters, rarities, duel rules, texts), actions (open pack, duel, stats), cues (pack opened, duel), its SQLite file (players, inventory counts, active character, loadouts, duel results) and its web page.
- **Infrastructure stays feature-agnostic.** The milestones below need a few **generic extensions** to `tg_runtime` / `tg_contracts` / services, listed per milestone and marked *(generic)*.
- **Configuration:** the card catalog, packs and characters are settings of the `cards` feature, validated by Pydantic. Card types are a tagged union (`kind = "weapon" | "trait" | "burn_trait"`).

```
features/cards/src/tg_feature_cards/
  domain/        pure: models, rarities, pack roller, stats & modifiers, traits, combat engine, timeline
  store.py       SQLite: players, inventory, loadouts, duel results (migrations)
  actions.py     Twitch handlers: open pack, duel, stats
  web.py         player page API (M8)
  feature.py     settings model + setup()
  assets/        cue templates (pack opening, duel replay), card images, player page
```

## Milestones

Continuing the MVP numbering. Each milestone is a [GitHub milestone](https://github.com/simonkuhlo/twitch-game-project/milestones) with one issue per work piece below (#43–#65); the issues carry the small open questions. M8 (player page) and M9 (combat engine) don't depend on each other and could be built in either order.

| # | Milestone | Done when |
|---|-----------|-----------|
| 7 | **Cards and packs** (replaces looter) | Redeeming a pack's channel point reward pulls cards by the pack's rules, stores them, and the overlay shows them; looter is gone |
| 8 | **Player web page** (localhost/LAN) | A viewer logs in with Twitch on the local page, sees their inventory, picks a character and equips cards, with slot rules enforced |
| 9 | **Combat engine** (pure) | Two loadouts can be simulated into a timeline; all example traits from the design doc are expressible in config and covered by tests; a dev command simulates duels |
| 10 | **Duels on stream** | Two viewers duel via chat, the overlay replays the fight, burned cards are consumed, stats and leaderboard work |
| 11 | **Polish, admin and balancing** | The streamer can manage players and the catalog comfortably and check balance with simulated win rates |

### M7: Cards and packs

Decisions made while building it: #50–#55. The runtime cue duration (issue #60, planned for M10) was pulled into M7 for the pack reveal.

Work pieces:

- `cards` feature skeleton; remove the `looter` feature (package, config, docs, import-linter entries).
- Domain models: card base (`id`, `name`, `kind`, `size`, `rarity`, image), weapon card attributes (weapon type, action type, damage, accuracy, cycle time, reload time, max loaded ammo, crit multiplier), trait and burn trait cards (trait definitions are only stored here; their behaviour comes in M9).
- Rarities configurable like the looter's (key, name, color), not a fixed enum in code.
- Characters: base stats (max health, accuracy, crit chance, action rate), slot groups (amount, name, whitelist by card kind or none), default character.
- Packs: card amount as a weighted pool, whitelist (card ids and/or card kinds; empty = all), rarity pool with weights. Validation at startup: every pack can actually produce a card for each rarity with weight > 0.
- Pack roller (pure, seeded) and storage (players, inventory counts).
- Open-pack action, overlay cue showing all pulled cards, chat command for the own collection.

Small open questions:

- **One reward per pack.** Actions are declared in code with fixed names, but packs are configured by the streamer, and each pack needs its own reward. Recommended: a *(generic)* `args` table on triggers that is passed through in `ActionTriggered`, so one `open_pack` action has one trigger per pack (`{ kind = "channel_points", title = "Open starter pack", args = { pack = "starter" } }`). Alternative: features may register actions dynamically from their settings.
- How does a pack roll combine amount, whitelist and rarity: roll rarity per card, then a card of that rarity within the whitelist (the looter's two-step roll)? What if a rolled rarity has no card in the whitelist: reroll, or forbid by validation?
- Should duplicates be capped (max copies per card)?
- Overlay: one cue for the whole pack (cards revealed one after another) or one cue per card?
- Until M8 exists, are new cards auto-equipped into free slots? (Cheap, and makes the M10 demo work without the page.)
- Existing looter inventories are not migrated (assumption: test data only).
- Feature key / name: `cards`, `tgame`, `arena`, ...?
- Large catalogs in one `config/features/cards.toml`: fine at first; splitting a feature's config into several files would be a *(generic)* config loader extension.

### M8: Player web page (localhost/LAN)

Done; decisions #56–#60.

Work pieces:

- *(generic)* A way for features to contribute HTTP routes and static pages that infrastructure serves without knowing the feature. Recommended: `FeatureContext` gets a method to register an API router and a page folder, and a web server mounts them under `/f/<feature>/`. Which service hosts it is an open question (see below).
- *(generic)* Viewer login with Twitch OAuth (the viewer's Twitch user id must match `Viewer.id` from EventSub) and a session cookie; a dev login (pick a viewer) for testing.
- Feature API: inventory, characters, active character, loadout read/write with slot validation (size, whitelist, card counts).
- Player page: inventory, character choice, loadout editor.

Small open questions:

- ~~Which server hosts the player page~~: the game host (#56).
- ~~Twitch OAuth flow for viewers~~: device code by default, redirect as an option (#57).
- ~~Slot rules~~: settled in M7 (#52): capacity per group, invalid entries ignored.
- ~~Frontend technology~~: Preact + htm, vendored (#58).
- ~~Security~~: #59.

### M9: Combat engine (pure)

Done; decisions #61–#67.

Work pieces:

- Stats and modifiers: base values plus modifiers (add, multiply), with a defined order of application and an optional duration in seconds. Applies to character stats (accuracy, crit chance, action rate, health) and weapon stats (damage, accuracy, cycle/reload time, crit multiplier).
- Weapon state machine (ready → cycling / reloading → ready) on the virtual clock; ammo (`max loaded ammo = 0` means infinite).
- Character loop: wait for the action rate, pick the first available action (*Use weapon*: first ready weapon in slot order), else *do nothing*.
- Use weapon: the steps from the design doc (ammo check, ammo, hit roll, base damage, crit roll, apply damage, cycle/reload).
- Trait building blocks (#44) with triggers, filters, effects; burn traits fire once and are reported as consumed.
- Timeline output: typed events with timestamps; the result (winner, burned cards per side).
- Seeded RNG; a dev command that simulates a duel between two configured loadouts and prints the timeline.
- Tests: every step of *Use weapon*, the weapon states, and each example trait (Fanning, Quick hand, Unnamed, Scoped Weapon, Smoke bomb, Resilience).

Small open questions:

- ~~Combining accuracy and crit chance~~: #61.
- ~~Fights nobody can win~~: time limit, draw (#62).
- ~~Targets, start, tie-breaks, starting ammo~~: #65.
- ~~Trait vocabulary; Smoke Bomb's "all players"~~: #63, #66.

### M10: Duels on stream

Done; decisions #68–#74.

Work pieces:

- Matchmaking via chat: challenge a viewer (`!duel @name`) with accept, and/or a queue (`!duel` pairs the next two). Cooldowns and timeouts in config.
- Run the simulation, store the result (win/loss counters, duel history), consume burned cards (#46) in one transaction.
- Overlay duel cue that replays the timeline: characters, health bars, shots, misses, crits, trait activations.
- ~~*(generic)* `PlayCue` with a duration chosen at runtime~~: done in M7 (#55).
- Chat result message, `!duelstats` / leaderboard.
- Scenario config: which scene enables duels.

Small open questions:

- ~~Challenge, queue or both; missing weapon~~: #68, #74.
- ~~Chat command or channel points~~: #69.
- ~~Several duels at once~~: queued (#70).
- ~~Replay speed~~: #71.
- ~~Visualization~~: bars, popups and a character image per archetype (`image`, default SVG), pure CSS (#72).

### M11: Polish, admin and balancing

- ~~Admin actions~~: done on the player page's admin area instead of the manager (#62, decision #75).
- ~~Balancing tool~~: the admin area's *Balancing* page, a win-rate matrix over every pair of loadouts (#63, decision #76).
- ~~Duel stats and history on the player page~~ (#64).
- ~~A comfortable catalog editor~~: the admin area's *Card catalog* page, plus long lists in the manager's form get a filter, duplicate and live names (#65, decision #76).

## Later (not on this roadmap)

- Co-op boss fight with a real-time driver around the engine and viewer interventions via channel points.
- More combat actions (Heal) and player-controlled action order.
- Making the player page public (tunnel or hosting) or a Twitch Extension.
- Duel rewards (packs) with anti-farming rules.
