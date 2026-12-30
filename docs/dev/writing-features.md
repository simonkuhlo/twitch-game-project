# Writing a feature

A feature is a self-contained package under `features/` that adds actions (things viewers can do) and cues (things shown in the overlay). Adding one changes nothing outside its folder, except registering it in the root `pyproject.toml` (installation and import rules) and enabling it in `config/app.toml`.

The [cards](../../features/cards/) feature is the reference example. It is larger than a new feature needs to be; its `feature.py`, `settings.py`, `defaults.toml`, `store/` and tests show every part of the API. Its `domain/` package shows how to keep the rules free of IO, and `admin/`, `collections/` and `duels/` how to group a larger feature by topic. Once other modules need the settings, move them out of `feature.py` into `settings.py`: `feature.py` imports everything, so nothing can import it back.

## 1. Create the package

Pick a short key, lowercase with no spaces (e.g. `duel`). The layout:

```
features/duel/
  pyproject.toml
  README.md                      user-facing docs for this feature (required, see step 7)
  docs/<topic>.md                more pages, once the README gets long
  src/tg_feature_duel/
    __init__.py                  exports `feature`
    feature.py                   settings model + setup()
    defaults.toml                default settings, actions, cues
    py.typed                     empty file: "this package has type hints"
    assets/
      cues/<cue>.html            overlay templates
      images/...                 any media the templates use
  tests/
    test_duel.py
```

`pyproject.toml`:

```toml
[project]
name = "tg-feature-duel"
version = "0.1.0"
description = "One line about the feature"
requires-python = ">=3.14"
# Every package the code imports (plus e.g. "fastapi>=0.120" for a player page router).
dependencies = ["tg-contracts", "tg-runtime", "pydantic>=2.12"]

# How the system finds the feature. The name on the left must equal the feature key.
[project.entry-points."tgame.features"]
duel = "tg_feature_duel:feature"

[tool.uv.sources]
tg-contracts = { workspace = true }
tg-runtime = { workspace = true }

[build-system]
requires = ["uv_build>=0.14,<0.15"]
build-backend = "uv_build"
```

## 2. Define settings and setup

`feature.py`:

```python
from pydantic import BaseModel, ConfigDict
from tg_contracts import ActionTriggered
from tg_runtime import FeatureContext


class DuelSettings(BaseModel):
    # extra="forbid": typos in config become errors.
    # use_attribute_docstrings: field docstrings become help texts in the manager UI.
    model_config = ConfigDict(frozen=True, extra="forbid", use_attribute_docstrings=True)

    winner_text: str
    """Shown when a duel ends. {winner} is replaced by the winner's name."""


def setup(ctx: FeatureContext[DuelSettings]) -> None:
    async def challenge(event: ActionTriggered) -> None:
        await ctx.play_cue("duel_started", challenger=event.viewer.display_name)

    ctx.action("challenge", challenge)
```

`__init__.py`:

```python
from pathlib import Path

from tg_runtime import FeatureDefinition

from tg_feature_duel.feature import DuelSettings, setup

feature = FeatureDefinition(
    key="duel",
    root=Path(__file__).parent,  # where defaults.toml and assets/ are
    settings_model=DuelSettings,
    setup=setup,
)
```

Every tunable value (texts, numbers, timings) goes in the settings model, never as a literal in the handler.

The [manager UI](../guide/manager.md#settings) builds its settings form from the model's JSON schema, so the feature gets a settings page (`features/duel`) without any other change. Plain fields, nested models, lists, `dict[str, Model]`, `X | None`, `Literal[...]` and tagged unions get proper form controls; anything else is edited as JSON text. Use `pydantic.SecretStr` for secrets: the UI never shows or writes them.

## 3. Write `defaults.toml`

It has to contain an `[actions.*]` entry for every action a `[cues.*]` or `[live_cues.*]` entry for every cue the code uses, and an `[overlays.*]` entry for every overlay of its own. Otherwise `ctx.action`, `ctx.play_cue`, `ctx.start_live_cue` and `ctx.overlay` raise a `ConfigError`.

```toml
[settings]
winner_text = "{winner} wins!"

[actions.challenge]
triggers = [{ kind = "chat_command", command = "duel" }]

[cues.duel_started]
template = "cues/duel_started.html"
duration_ms = 3000
```

The file format is described in [Configuration → Feature files](../guide/configuration.md#feature-files).

## 4. Write the templates

Put templates in `assets/cues/` and media next to them. Template syntax and rules are in [Overlay → Templates](../guide/overlay.md#templates). Prefix CSS classes with the feature key. Take colours and fonts from the shared [theme](../guide/overlay.md#theme) (`--tg-*` variables, `.tg-panel`) instead of defining a palette of your own, and keep a larger cue's style in its own include (`cues/<cue>-style.html`, no placeholders) next to its markup.

### Live cues

For something that changes while it is shown and has no fixed end, use a live cue: a `[live_cues.<name>]` entry with a `script` instead of a template. How to write the script is in [Overlay → Live cues](../guide/overlay.md#live-cues). In Python:

```python
watch = Stopwatch()  # from tg_runtime; only if the cue goes along with time
cue = await ctx.start_live_cue(
    "fight", clock=watch.clock(), fighters={"ann": {"name": "Ann", "health": 100}}
)
await cue.update({"fighters": {"ann": {"health": 80}}}, events=[{"t": 3.2, "hit": "ann"}])
watch.pause()
await cue.update(clock=watch.clock())
await cue.end({"winner": "Boss"})
```

- The **state** has to be enough to draw the cue at any time: a page opened later gets only that. Keep its size bounded; don't collect a history in it.
- `update` takes **changes**, not the whole state. They are a [JSON merge patch](https://www.rfc-editor.org/rfc/rfc7396): tables are merged key by key, `None` removes a key, lists are replaced. So give things that change one by one a key each (`fighters.ann`) instead of putting them in a list.
- **Events** are for effects and are not kept. Give them the time they happened, so the script can show them with `clock.at`.
- The **clock** runs on by itself on the page. Send it when it is paused or goes on, and with regular updates to stay exact.
- Live cues that are still open end when the game host stops.

The overlay's countdown (`services/overlay/src/tg_overlay/countdown.py` and `assets/cues/countdown.js`) is a complete small example.

### An overlay of its own

For something big, or something that is always there, give the feature a page of its own: an `[overlays.<name>]` entry with a `script`. The streamer adds it to OBS as a source of its own. How to write the script, and the kit's building blocks for it, are in [Overlay → Feature overlays](../guide/overlay.md#feature-overlays). In Python:

```python
overlay = ctx.overlay("fight")  # the same object every time


async def duel(a: Player, b: Player) -> None:
    async with ctx.stage("fight", f"Duel: {a.name} against {b.name}"):
        watch = Stopwatch()  # from tg_runtime
        await overlay.show({"fighters": {...}}, clock=watch.clock())
        try:
            await overlay.update(
                {"fighters": {"ann": {"health": 80}}}, events=[{"t": 3.2, "hit": "ann"}]
            )
            ...
        finally:
            await overlay.clear()
```

- **State, changes, events and clock** work as for [live cues](#live-cues). `show` replaces everything and may start the clock at 0 again; `clear` shows nothing. The page stays open and its script loaded, so there is nothing to start or end.
- The overlay keeps the state itself, also while the overlay service is stopped, and is cleared when the game host stops.

**Book the stage** (`ctx.stage`) before you show something that others must not cover. It waits until the [stage](../guide/overlay.md#stages) of that overlay is free, and keeps it until the block ends. Features don't have to know about each other for that: the streamer decides which overlays share a stage.

- The page is `buffer_ms` behind and may still fade out. Keep the stage a moment longer than the show, as the demo does (`LEAVES_S`).
- `max_wait=…` raises `StageBusyError` if the stage isn't free in that many seconds (`0`: right now). Let it out of an action handler, and the redemption is refunded. `ctx.stage_is_busy("fight")` only asks, e.g. to tell the viewer that it takes a moment.
- The streamer can **cancel** a show. The block sees `asyncio.CancelledError` where it waits, so clean up with `finally`, and don't swallow the error. Behind the block it is a `ShowCancelledError`: catch it there if the task goes on, e.g. in a queue, or if something has to be refunded. In a handler or in `ctx.spawn` it needs no handling: it is only a line in the log.
- Take what belongs to the show (a fee, a reward) into account: everything after the `async with` is skipped when it was cancelled.
- A task can have only one stage at a time. Booking a second one raises a `RuntimeError`.
- Don't book the stage for something that is always there, or no other feature gets a turn. Its script can make room in `stage(taken)`.

The demo (`services/overlay/src/tg_overlay/demo.py` and `assets/overlays/demo.js`) is a complete small example.

### Looks stay out of code

`test_boundaries.py` fails with file and line for:

- **Names of images, sounds, stylesheets and fonts, and colours, in Python.** Make them settings: defaults in a settings model are fine, and so is code that handles file types (`".png"`). It doesn't notice sizes or markup.
- **Colours that aren't the theme's in the [player page and admin area](#player-page)** (`#fff`, `rgb(…)`, `red`): they would stay the same in every theme. Use the variables of `/static/player.css`, e.g. `var(--muted)`; for a shade, `color-mix(in srgb, var(--accent) 80%, black)`. Cue templates, themes and dev tools aren't searched.

If a line is right as it is, e.g. a colour that is data and not a look, say why at its end: `const FIRST = "#9147FF"; // look-ok: saved in the reward`.

## 5. What the context offers

`FeatureContext[S]` is everything a feature may use:

| Member | Purpose |
|--------|---------|
| `ctx.key` | The feature key |
| `ctx.settings` | The validated settings model instance (type `S`) |
| `ctx.action(name, handler)` | Register the handler for `[actions.<name>]`. The handler receives `ActionTriggered` |
| `ctx.switch_action(name, on=...)` | Make an action available or not while the game runs, see [below](#switching-actions-on-and-off) |
| `await ctx.play_cue(name, *, duration_ms=None, **data)` | Show `[cues.<name>]` in the overlay. Data values must be JSON-compatible (lists of tables work with `{{#each}}` in templates). `duration_ms` replaces the configured duration for this one time |
| `await ctx.start_live_cue(name, *, clock=None, **state)` | Show `[live_cues.<name>]` until it is ended; returns a `LiveCue`. See [Live cues](#live-cues) |
| `ctx.overlay(name)` | The `Overlay` of `[overlays.<name>]`: `show`, `update`, `clear`, `state`. See [above](#an-overlay-of-its-own) |
| `async with ctx.stage(overlay, title, *, max_wait=None)`, `ctx.stage_is_busy(overlay)` | Wait for the stage of `[overlays.<overlay>]` and keep it while the block runs. `title` is what the streamer sees on the dashboard |
| `await ctx.publish(message)` | Publish any message, e.g. `CompleteRedemption` |
| `ctx.subscribe(MessageType, handler)` | Listen to bus messages; cancelled automatically when the game host stops |
| `ctx.open_storage(migrations, prepare=None)` | The feature's own SQLite database; see below. Call once, in `setup` |
| `ctx.on_start(prepare)` | Have the host await the `async` function `prepare` once, after the setup of all features and before anything reaches them, e.g. to read something from the storage. If it fails, the game doesn't start. Call in `setup` |
| `ctx.feature` | The `LoadedFeature`: `settings`, `config`, `triggers(name)` and `files_dir` (see [Files](#files)) |
| `ctx.page_url()` | URL of this feature's player page (`/f/<key>/`), built from `config/web.toml` (`public_url`, else `host` and `port`; never `0.0.0.0`); `None` when the player page is not served. Use it for links instead of a hardcoded URL |
| `ctx.web(*, title, router=None, pages=None)` | Contribute to the [player page](../guide/player-page.md): an API router and/or a folder of pages; see below. Call once, in `setup` |
| `ctx.admin(*, title, router=None, tabs=None, find_players=None, columns=None, pages=None, tools=None)` | Contribute to the [admin area](#admin-area). Call once, in `setup`, after `ctx.web(...)` |
| `ctx.guided_setup(*, title, module, ready)`, `await ctx.report_setup(ready=...)` | Contribute a [guided setup](#guided-setup) and tell when its state changes. Call `guided_setup` once, in `setup`, after `ctx.web(...)` |
| `await ctx.read_settings()`, `ctx.save_settings(...)`, `ctx.save_triggers(...)` | Read and change the feature's own config file through the manager, see [below](#editing-the-features-own-settings-and-triggers) |
| `ctx.spawn(coroutine, *, name)` | Run work in the background that outlives the handler, e.g. a loop working through a queue. Cancelled when the game host stops; an exception is logged. Call from a handler, not in `setup` |

Handlers are `async` functions. Return quickly: the game host waits for a handler before routing the next action, so long waits (e.g. until an overlay cue has finished) belong in a task started with `ctx.spawn`. The cards feature's duel replay queue is an example (`features/cards/src/tg_feature_cards/duels/queue.py`). If an action handler raises, the error is logged, a channel point redemption is refunded, and the system continues.

**Logging:** use `logging.getLogger(__name__)`. Lines logged while an action handler runs automatically carry `service=game`, `action`, `viewer` and `redemption` as fields, so you don't need to repeat them in the message. To add your own, `logger.info("Rolled %s", item, extra=log_fields(rarity=rarity))` (`from tg_runtime import log_fields`). See [Architecture → Logging](architecture.md#logging).

**Redemptions are delivered once.** The Twitch gateway makes sure the same redemption never triggers your handler twice, also across restarts, so handlers don't need their own duplicate check.

If an `ActionTriggered` has a `chat_message_id`, it came from a chat command; publish `SendChatMessage(text=..., reply_to_message_id=event.chat_message_id)` to answer in a thread.

If an `ActionTriggered` has a `redemption_id`, it came from a channel point reward. Publish `CompleteRedemption(redemption_id=..., outcome="fulfilled")` when done, or `outcome="canceled"` to refund the viewer.

`event.args` holds the [args](../guide/configuration.md#trigger-args) of the trigger that was used. Use them when one action should do slightly different things depending on the reward or command, like the cards feature's `open_pack`, which reads `event.args["pack"]`. Document the args your action expects in the feature's documentation, and check them in [`validate`](#checking-the-configuration), so a typo is found before the game starts.

### Switching actions on and off

Some actions only make sense at certain times, e.g. joining something that is running right now. Switch such an action off in `setup`, and on when its time comes:

```python
def setup(ctx: FeatureContext[RaceSettings]) -> None:
    ctx.action("join", join)
    ctx.switch_action("join", on=False)  # until a race starts


# later, when a race starts:
ctx.switch_action("join", on=True)
ctx.switch_action("practice", on=False)
```

- An action is available only if it is switched on **and** the active [scenario](../guide/configuration.md#scenariostoml) offers it. Every action is on until the feature switches it off; this isn't remembered across restarts.
- The switch applies at once: the handler isn't called while the action is off. Its reward and chat command follow in the background. `switch_action` isn't `async` and never waits for Twitch, which takes a moment to show or hide a reward.
- So a viewer may still redeem a reward that was just switched off. The game host refunds it; the feature has nothing to do.
- Redemptions the handler accepted *before* the switch stay the feature's to complete or refund.
- An action with `enabled = false` in the config stays off whatever the feature switches.

### Checking the configuration

The settings model checks the settings. What it can't see, like the `args` of triggers, is checked by an optional function passed as `FeatureDefinition(..., validate=validate)`:

```python
def validate(feature: LoadedFeature[DuelSettings]) -> None:
    for number, trigger in enumerate(feature.triggers("challenge")):
        if "arena" not in trigger.args:
            raise ConfigError(f"actions.challenge.triggers.{number}.args.arena is missing")
```

It runs every time the configuration is loaded, so `tgame check` and a save in the manager refuse the config too, not only the start of the game. Raise `ConfigError` and name the key; log a warning for something the feature can start without. Read the feature's own [files](#files) if needed, but don't change anything. `feature.settings`, `feature.config` and `feature.triggers(name)` give the loaded values. That every configured action exists in `defaults.toml` is checked for you.

### Storage

A feature that keeps data gets its own SQLite file, `<storage.data_dir>/<key>.sqlite3`. No other feature can see its tables.

```python
MIGRATIONS = [
    "CREATE TABLE wins (viewer_id TEXT PRIMARY KEY, count INTEGER NOT NULL)",  # 1
    "ALTER TABLE wins ADD COLUMN last_win TEXT",  # 2, added later
]


def setup(ctx: FeatureContext[DuelSettings]) -> None:
    storage = ctx.open_storage(MIGRATIONS)

    def add_win(db: sqlite3.Connection, viewer_id: str) -> None:
        db.execute(
            "INSERT INTO wins VALUES (?, 1) ON CONFLICT (viewer_id) DO UPDATE SET count = count + 1",
            (viewer_id,),
        )

    async def challenge(event: ActionTriggered) -> None:
        await storage.run(partial(add_win, viewer_id=event.viewer.id))
```

- **`await storage.run(fn)`** calls `fn(connection)` with a standard `sqlite3.Connection` and returns its result. It runs on the database's own worker thread, so the event loop never blocks. Each call is **one transaction**: committed when `fn` returns, rolled back when it raises. Calls never overlap.
- **Migrations** are SQL scripts. The database remembers how many it has applied (`PRAGMA user_version`) and applies the missing ones, in order, when it is first used. Each migration and its version bump form one transaction. **Never change a released migration**; append a new one. A database written by a newer version (more migrations than the code knows) is refused.
- **`prepare`** is an optional function `prepare(connection)` that runs each time the database is opened, after the migrations, in one transaction. Use it for changes that depend on the config, which a migration can't see; it must cope with running again. If it raises, nothing is changed and the database isn't opened.
- The database is opened on first use and closed when the game host stops.
- In tests, pass `data_dir=tmp_path` to `FeatureContext(...)` and close it with `await ctx.close()`.

### Files

Files that belong to the streamer rather than to the package (uploads, collections, anything the feature writes itself) go into the feature's own folder, `<storage.data_dir>/<key>/`: `feature.files_dir` in `validate`, `ctx.feature.files_dir` in `setup`. It is `None` when the feature is loaded without a data folder, and nothing creates it for you.

To show some of them in the overlay and on the player page, name the subfolders in the definition:

```python
feature = FeatureDefinition(..., served_folders=("pictures",))
```

`<data_dir>/duel/pictures/a.png` is then the asset `pictures/a.png`, exactly as if it were in `assets/`: same URLs, same override folder. Everything else in the folder stays private. The cards feature serves its collections' images this way.

### Player page

Viewers log in to the [player page](../guide/player-page.md); a feature can add its own page there and an API behind it:

```python
from fastapi import APIRouter
from tg_runtime import CurrentViewer


def player_router(storage: FeatureStorage) -> APIRouter:
    router = APIRouter()

    @router.get("/wins")
    async def wins(viewer: CurrentViewer) -> dict[str, int]:
        count = await storage.run(partial(wins_of, viewer_id=viewer.id))
        return {"wins": count}

    return router


def setup(ctx: FeatureContext[DuelSettings]) -> None:
    storage = ctx.open_storage(MIGRATIONS)
    ctx.web(title=ctx.settings.page_title, router=player_router(storage), pages="pages")
```

- The **router** is served under `/f/<key>/api/`, here `GET /f/duel/api/wins`. A route that takes a `CurrentViewer` parameter gets the logged-in `Viewer` (the same `id` as `ActionTriggered.viewer.id` from Twitch); without a login the request is answered with `401` before the route runs.
- **Changes** (`POST`, `PUT`, `DELETE`) only reach a route with the `X-Tgame` header; the shared `api()` helper sends it. Check every rule on the server again: the page is only a convenience.
- **`pages`** is a folder in the feature package with an `index.html`, served under `/f/<key>/` and listed on the start page with `title`. The feature's `assets/` folder is served under `/f/<key>/assets/` too (images for cards etc.); files in the project's override folder (`assets/<key>/...`) replace them, like in the overlay.
- Pages are plain HTML and ES modules, no build step. Import the shared helpers by URL: `import { html, render, useState, api, Page } from "/static/player.js";` gives you the [frontend kit](architecture.md#frontend-kit) shared with the manager UI ([Preact](https://preactjs.com/) with [htm](https://github.com/developit/htm) templates (`` html`<div>${x}</div>` ``), `api(method, path, body)`, `useSocket`, `ActionButton`, `StatusPill`, `Banner`, `loadStyles`) plus `<Page feature="duel" title="…">`, the common frame with login. Style with `/static/player.css` and its CSS variables, never with colours of your own ([a test checks it](#looks-stay-out-of-code)): viewers can choose a dark [theme](../guide/player-page.md#themes); `<Page wide>` uses more of a large screen.
- **Addresses:** a page can have addresses below its own, e.g. a tab per topic at `/f/<key>/<tab>`. Every address there that names no file shows the same `index.html`, which reads it: call `useRouter("/f/<key>")` once, then use plain links, `pathBelow(useLocation().path, "/f/<key>")`, `useQueryState` for search and filters, and `useLeaveGuard` for unsaved changes ([frontend kit](architecture.md#frontend-kit)). Style the links between tabs with `.tab-links`. A Twitch login returns to the address it started from. Name scripts and styles by absolute URL (`/f/<key>/app.js`), since the page is shown at any depth; `api` and `assets` can't be used as names. Example: `features/cards/src/tg_feature_cards/pages/app.js`.
- A form for a settings-like model (admin tools, for example) needn't be written by hand: the kit's [schema form](architecture.md#the-schema-form) builds one from a JSON schema (`import { SchemaForm } from "/static/common/form/form.js";`).
- Test the router without the game host: mount it in a small FastAPI app whose middleware sets `request.state.viewer`; see `features/cards/tests/test_player_api.py`. To try the pages in a browser, serve them with `PageFiles` from `tg_runtime`, like the game host does; see `features/cards/tests/test_card_pages.py`.

### Admin area

The player page has an [admin area](../guide/player-page.md#admin-area) at `/admin`: a list of all players, a page with tabs for each player, and pages and tools that aren't about one player. Contribute yours in `setup`, after `ctx.web(...)`:

```python
from tg_runtime import CurrentAdmin, PlayerRow


def admin_router(storage: FeatureStorage) -> APIRouter:
    router = APIRouter()

    @router.delete("/players/{player_id}/wins")
    async def reset_wins(player_id: str, admin: CurrentAdmin) -> dict[str, int]:
        await storage.run(partial(reset_wins_of, player_id=player_id))
        logger.info("Admin %s reset the wins of %s", admin.login, player_id)
        return {"wins": 0}

    return router


async def find_players(query: str) -> list[PlayerRow]:
    found = await storage.run(partial(players_matching, query=query))
    return [PlayerRow(player, {"wins": wins}) for player, wins in found]


ctx.admin(
    title="Duels",
    router=admin_router(storage),
    tabs={ctx.settings.wins_title: "player/wins.js"},
    find_players=find_players,
    columns={"wins": ctx.settings.wins_title},
    tools={ctx.settings.tuning_title: "tuning.js"},
)
```

- The **router** is served under `/f/<key>/api/admin/`, here `DELETE /f/duel/api/admin/players/<id>/wins`. The server lets only admins through, for every route of it, whether the route asks for `CurrentAdmin` or not. Take `CurrentAdmin` when you want to know who made the change: an `Admin` with a `login` for the log. It is not a `Viewer`: the streamer can come from the manager [without a login](../guide/player-page.md#opened-from-the-manager), then `viewer` is `None`. Never treat an admin as a player.
- **`tabs`** maps titles to modules in your `pages` folder that export `PlayerTab({ player, base })` (`player` is a `Viewer`: `id`, `login`, `display_name`). Give each topic a tab of its own instead of one long page. If several features have tabs, `title` is put in front of theirs.
- **`find_players(query)`** returns all of your players whose login or display name contains `query` (any case; empty: everyone), each as a `PlayerRow` with values for your **`columns`** (key → title). The player list merges the features' answers by id, sorts them, and only then cuts the list, so sorting covers everybody. Use one type per column; numbers are sorted as numbers. Escape `%` and `_` if you use SQL `LIKE` (see `store.find_players` in the cards feature).
- **`pages`** and **`tools`** map titles to modules that export `AdminPage({ base })`: pages that aren't about one player. A page has an entry of its own in the menu (the cards feature's *Card catalog*), tools are listed together under *Tools* (*Balancing*, *Simulators*). This is where a feature's admin pages go; the manager UI has no feature pages (decision #80).
- **Addresses:** the module's file name without its ending is part of the address: `/admin/players/<id>/<feature>/<name>` for a tab, `/admin/f/<feature>/<name>` for a page or tool. `base` is that address. Everything below it is yours: use plain links (`<a href=${`${base}/deep`}>`) and read where you are with `pathBelow(useLocation().path, base)`; the page isn't loaded again. Keep search and filters in the address with `useQueryState`, and ask before unsaved changes are lost with `useLeaveGuard`.
- **Building blocks** from `/static/player.js`: `SearchBox`, `Choice` and `DataTable` for lists, `ActionButton` (disabled while its request runs, can ask for confirmation), the rest of the [frontend kit](architecture.md#frontend-kit). `/static/admin.css` styles tables, `.tab-links`, `.row`, `button.danger` and `.notice`. Modules run inside the shared admin page, so load your own styles with `loadStyles("/f/<key>/x.css")`. Take titles from settings, like every text.
- Test the router like the player router, with a middleware that sets `request.state.viewer` and `request.state.admin = Admin(login=...)`; see `features/cards/tests/admin/`.

### Guided setup

If your feature needs something from the streamer before viewers can use it, contribute a guided setup. The manager lists the setups of all features with their state, in its own [guided setup](../guide/manager.md#guided-setup) and on the dashboard, and opens yours with one click. It knows no feature by name; your feature only has to call, in `setup`, after `ctx.web(...)`:

```python
ctx.guided_setup(
    title=ctx.settings.setup_title,  # e.g. "Duels", shown as "Setup: Duels"
    module="setup.js",
    ready=len(ctx.settings.arenas) > 0,
)
```

- **`title`** is the name of your feature, from its settings. The manager and the admin area show it as *Setup: …*, so all setups are named alike; don't add "Setup" yourself.
- **`ready`** says whether the feature can be used *now*. Read it from the running system, don't remember that somebody clicked through the setup: then it is still right after the configuration changed. If it can change without a restart, call `await ctx.report_setup(ready=...)` when it does.
- **`module`** is a file in your `pages` folder that exports `SetupPage({ base })`. It is shown in the [admin area](#admin-area) at `/admin/setup/<key>`, so it uses your admin router and everything the admin area's pages can use. The admin area's menu shows it while the feature isn't ready.
- **Steps:** the wizard of the manager's setup is part of the kit. Compute `done` from data here too:

```js
import { html, restartSystem, ActionButton } from "/static/player.js";
import { Status, Wizard } from "/static/common/wizard.js";

const STEPS = [
  { key: "arena", title: "Choose an arena", component: ArenaStep, done: ({ arenas }) => arenas.length > 0 },
  { key: "test", title: "Try it", component: TestStep, done: ({ played }) => played },
];

export const SetupPage = () => html`<${Wizard} steps=${STEPS} props=${useMyData()} />`;
```

- **Restarting:** settings a step saves (see [below](#editing-the-features-own-settings-and-triggers)) apply after a restart. `await restartSystem()` asks the manager for one and returns when the page can go on; it throws if the game doesn't come back. Ask before (`confirm` of `ActionButton`) if somebody could be playing. Without the manager there is no restart, and it says so.
- Features without anything to set up don't call `guided_setup` and aren't listed.

`features/cards/src/tg_feature_cards/pages/setup.js` is a complete example, `services/manager/tests/test_feature_setups.py` a minimal feature.

### Editing the feature's own settings and triggers

Config files belong to the manager, so a feature that wants an editor for its settings (like the cards feature's catalog editor) asks the manager over the bus:

```python
reported = await ctx.read_settings()  # FeatureSettingsReported: settings, version, error, locked
changed = {**(reported.settings or {}), "rounds": 5}
result = await ctx.save_settings(changed, version=reported.version)
# result.outcome: "saved" | "unchanged" | "invalid" (result.problems) | "stale" (read again)
```

- `settings` is the whole `[settings]` table as saved (defaults and all layers), not what runs now. Send back the whole table; the manager writes only what changed, keeps comments, and checks the whole system first, like its settings page.
- Saved settings apply after a **system restart**; the manager shows its *restart to apply* banner. Tell the user.
- Without a manager (some tests and tools) all of these raise `NoReplyError` after two seconds; answer `503`.
- Paths in `problems` and `locked` are relative to `settings`, e.g. `("cards", 3, "weapon", "damage")` (the `weapon` part is the union's tag).

The triggers of the feature's own actions work the same way, one action at a time (the cards feature's pack editor saves a pack's reward this way):

```python
reported = await ctx.read_settings()  # triggers: action name -> its triggers; locked_triggers
triggers = [*reported.triggers["roll"], ChannelPointTrigger(title="Roll", cost=100)]
result = await ctx.save_triggers("roll", triggers, version=reported.version)
```

- Send back all triggers of the action, also those your page doesn't show. Paths in `problems` are relative to the list, e.g. `(0, "cost")`.
- `triggers` is empty while the saved config is invalid: look at `error` before you change anything.
- An action in `locked_triggers` is set in a local file or environment variable and can't be saved.

**Keep the admin area complete.** Whatever a feature stores about a player must be visible and editable in its admin tabs. When you add player data or a new way to change it (a new table, column, counter, item kind…), extend the feature's admin router and tabs, its tests and the admin section of its README in the same change.

### Demo data

[`tgame sandbox`](../guide/cli.md#tgame-sandbox) starts a second instance to try things out. Give your feature something to show there:

```python
feature = FeatureDefinition(
    ...,
    demo=FeatureDemo(config=DEMO / "config.toml", files=DEMO / "files", fill=fill),
)


async def fill(ctx: FeatureContext[DuelSettings]) -> None:
    storage = ctx.open_storage(MIGRATIONS)
    await storage.run(add_demo_players)
```

- **`config`** takes the place of `config/features/<key>.toml`. The streamer's own file isn't used, because it may need data that isn't there.
- **`files`** (optional) is a folder that is copied to the feature's [files folder](#files).
- **`fill`** (optional) runs once before the sandbox starts, with both in place, and usually adds players. No other part of the system is running. Give players the id `dev-<name>`: then a dev login with that name shows their data.
- The real game never uses any of this. Without `demo`, the feature starts empty, with its defaults. With `--real-data` its database and files folder are copied instead, so keep data only there.

Example: `features/cards/src/tg_feature_cards/demo/`.

### Dev commands

A feature can ship its own command line tools as scripts in its `pyproject.toml`; `uv sync` installs them, and `uv run <name>` runs them. They load the feature's config themselves with `feature.load(ConfigStore(Path("config")))` and need nothing else running:

```toml
[project.scripts]
duel-sim = "tg_feature_duel.simulate:main"
```

Example: the cards feature's [`tgame-duel`](../../features/cards/docs/combat.md#dev-command-tgame-duel). Keep the logic such a tool exercises pure (no bus, no IO), so tests and the tool share it.

### Extending the API

If a feature needs something the context doesn't offer, extend the generic API in `tg_runtime` / `tg_contracts`. Never import a service or another feature.

## 6. Register, install, enable

1. Root `pyproject.toml`: add `"tg-feature-duel"` to `dependencies` and `tg-feature-duel = { workspace = true }` to `[tool.uv.sources]`.
2. Same file, `[tool.importlinter]`: add `"tg_feature_duel"` to `root_packages`, to `source_modules` of the *forbidden* contract and to `modules` of the *independence* contract. Then `uv run lint-imports` checks that the feature imports only `tg_runtime` and `tg_contracts`. `test_boundaries.py` fails if you forget one. `test_dependencies.py` fails if the feature's own `pyproject.toml` misses a package its code imports, or lists one it doesn't.
3. `uv sync`
4. `config/app.toml`: add `"duel"` to `features.enabled`.
5. `uv run tgame check` should list the feature and its actions.
6. `uv run tgame dev`, then `challenge SomeViewer`. The manager UI (http://127.0.0.1:8091/) shows the action and the cue in its *Events* tab, and the feature's settings under *Settings*.

## 7. Document and test

- **`features/duel/README.md`** documents the feature for users: what it does, its actions with their default triggers, every `[settings]` key, every cue with the data its template receives, and every live cue and overlay with its state and events. Once it gets long, split it by topic into pages in `features/duel/docs/`, and keep the README as the overview that links to them, like the [cards feature](../../features/cards/README.md). Add the feature to the table in [docs/README.md](../README.md). `test_docs.py` fails if the README is missing, or if a setting, action, cue or overlay is on none of the pages. When code or an error message points to a page, write `features/duel/docs/settings.md#a-heading`: the test checks that it exists.
- **Tests**: test handlers through a `FeatureContext` with an `InMemoryBus`, without importing the game host. See `features/cards/tests/test_feature.py`. At minimum:
  - the feature is discoverable: `discover_features()["duel"] is feature`
  - the shipped defaults are valid and every cue template and every script exists
  - each action publishes what it should
  - if the feature stores player data: its admin routes (see [Admin area](#admin-area))
- **Tests with the overlay or a whole system** also belong into the feature's `tests/`. Don't import a service; use the fixtures every test has (types in `tg_runtime.testing`, all of them in [Testing](architecture.md#testing)):

  ```python
  @pytest.mark.browser
  def test_the_challenge_is_shown(start_system: StartSystem, page: Page):
      system = start_system({"duel": "[settings]\nwinner_text = '{winner}!'\n"})
      page.goto(system.overlay_url)
      system.trigger("duel.challenge", "Ann")
      expect(page.get_by_text("Ann")).to_be_visible()
  ```

  `show_overlay(loaded_feature)` is faster and enough for a cue alone; see `features/cards/tests/system/test_boss_fight_cue.py`, and `test_system.py` next to it for a whole system.

## Removing a feature

Remove it from `config/app.toml` to disable it. To uninstall it, also remove its lines from the root `pyproject.toml` (dependency, source and the three `[tool.importlinter]` entries), its row in `docs/README.md`, and its folder, then run `uv sync`. Its tests go with it; all others still pass. Pages in `docs/` that link to it as an example need another one: the link check skips features that aren't there.
