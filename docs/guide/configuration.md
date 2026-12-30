# Configuration

All configuration is in TOML files in the `config/` folder. TOML is an INI-like format: `key = value`, `[table]` headers, `"strings"`, numbers, `true`/`false`, `[lists]` and `{ inline = "tables" }`. See [toml.io](https://toml.io/en/v1.0.0) for the full syntax.

You can edit the files by hand or in the [manager UI](manager.md#settings), which writes the same files.

Configuration is read **when the system starts**. After editing, press **Restart** in the manager UI (or quit `tgame` with `Ctrl+C` and start it again). Run `tgame check` to validate without starting. Overlay templates and images are the exception: they are read live; see [Overlay](overlay.md). `manager.toml` is read only when `tgame` itself starts.

## Files

| File | Contents |
|------|----------|
| [`config/app.toml`](#apptoml) | Which features are enabled, where feature data is stored |
| [`config/scenarios.toml`](#scenariostoml) | Which OBS scenes activate which scenario, and which actions each scenario offers |
| [`config/obs.toml`](#obstoml) | Connection to OBS |
| [`config/twitch.toml`](#twitchtoml) | Connection to Twitch |
| [`config/overlay.toml`](#overlaytoml) | Overlay web server and asset override folder |
| [`config/web.toml`](#webtoml) | The player page: address, how viewers log in, who is an admin |
| [`config/manager.toml`](#managertoml) | The manager UI's address, and whether services start automatically |
| [`config/features/<feature>.toml`](#feature-files) | One per feature: its settings, actions and cues |

Every file is optional; a missing file means "use the defaults".

Any file can have a **local companion**: `config/obs.local.toml` next to `config/obs.toml`, `config/features/cards.local.toml` next to `config/features/cards.toml`, and so on. Local files are git-ignored. Use them for passwords and for settings that only apply to your machine. The [guided setup](manager.md#guided-setup) saves the OBS password there for you.

## How values are combined

Each setting can come from four places. Later layers win:

1. **Built-in defaults.** Defined in code, or for features in the `defaults.toml` shipped inside the feature package.
2. **The config file**, e.g. `config/obs.toml`.
3. **The local file**, e.g. `config/obs.local.toml` (git-ignored).
4. **Environment variables.**

Tables are merged key by key. Any other value, including lists, is replaced as a whole. So if a feature's defaults define two triggers for an action and your config file defines one, the action has exactly your one trigger.

### Environment variables

Every setting can be overridden with an environment variable:

```
TGAME_<FILE>__<KEY>__<SUBKEY>=value
```

- `<FILE>` is the file name without `.toml`, in capitals. Subfolders are separated by `__`: `config/features/cards.toml` becomes `FEATURES__CARDS`.
- Nested keys are separated by double underscores `__`.
- Values are read as TOML values: `5` is a number, `true` a boolean, `["a", "b"]` a list. Anything that isn't valid TOML is taken as plain text, so `hello` and `"hello"` both mean the text `hello`.

Examples (PowerShell):

```powershell
$env:TGAME_OVERLAY__PORT = "9000"
$env:TGAME_FEATURES__CARDS__SETTINGS__AUTO_EQUIP = "false"
uv run tgame run
```

Environment variables are meant for temporary overrides. Keep normal settings in the files, and secrets in `*.local.toml` files.

## Errors

Invalid configuration stops the system from starting. `tgame check` prints the message and exits; `tgame run` and `tgame dev` keep the manager UI running and show it there, so you can fix it in the UI and press **Start**. The message looks like:

```
Invalid configuration in config\overlay.toml (or overlay.local.toml, TGAME_OVERLAY__* variables):
  - port: Input should be a valid integer, unable to parse string as an integer
```

The line names the key path (`actions.open_pack.triggers.0.cost`, where `0` is the first list entry) and what is wrong. Unknown keys are errors too (`Extra inputs are not permitted`), so typos don't go unnoticed. Other errors you may see:

| Message | Fix |
|---------|-----|
| `invalid TOML` | Syntax error in the file; the message gives line and column |
| `Feature 'x' is enabled but not installed` | Typo in `app.toml`, or the feature package isn't installed (`uv sync`) |
| `registers action 'x', but it has no [actions.x] entry` | A feature bug: its `defaults.toml` lacks the action |
| `feature 'x' has no action actions.y` | An `[actions.*]` entry in your config names an action the feature doesn't have (typo in the action name?) |
| `configures actions without a handler` | A feature bug: an action of its `defaults.toml` has no code behind it |
| `Scene 'x' belongs to two scenarios` | Each scene may be listed in only one scenario |
| `Fallback scenario 'x' is not defined` | `fallback` must name a table under `[scenarios]` |

Not an error, but logged as a warning at startup: `Scenario 'x': 'pattern' matches no enabled action`. This happens, for example, after disabling a feature that a scenario still lists. It is a warning rather than an error, so you can disable a feature without editing `scenarios.toml`.
---

## `app.toml`

```toml
[features]
enabled = ["cards"]

[storage]
data_dir = "data"
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `features.enabled` | list of feature keys | `[]` | Features to load, in this order. A feature that is installed but not listed is ignored completely |
| `storage.data_dir` | path | `"data"` | Folder for the features' databases, one file per feature (`data/cards.sqlite3`). Relative to the **current directory**. The `data/` folder is git-ignored |

## `scenarios.toml`

A **scenario** is a mode of the game that decides which actions viewers can use right now. The current OBS scene picks the scenario, so a busy game mode only runs during the matching part of your stream. See [OBS](obs.md) for how scenes are read.

```toml
# fallback = "lobby"

[scenarios.lobby]
scenes = ["Lobby", "Just Chatting"]
actions = ["cards.*"]

[scenarios.boss]
scenes = ["Gameplay"]
actions = ["boss.*", "cards.show_inventory"]
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `fallback` | scenario name, or omit | none | Scenario used when the current scene belongs to no scenario, or no scene is known yet (OBS not connected). Without it, no actions are available then |
| `scenarios.<name>` | table | | One table per scenario; the name is free to choose |
| `scenarios.<name>.scenes` | list of scene names | `[]` | OBS scenes that activate this scenario. Exact and case-sensitive: `"Lobby"` ≠ `"lobby"`. A scene may appear in only one scenario |
| `scenarios.<name>.actions` | list of action keys or patterns | `[]` | Actions available in this scenario. `*` matches anything: `"cards.*"` is every action of the cards feature, `"*"` is all actions |

What happens on a scene switch:

- **Into a scene of another scenario:** that scenario becomes active, and its actions (and, with Twitch, their rewards) become available. All others become unavailable.
- **Into a scene of no scenario:** the `fallback` becomes active, or nothing.
- **Into another scene of the same scenario:** nothing changes.

A feature can also switch off some of its actions for a while, e.g. those that only make sense while something is running. Listing an action here means it is available whenever its feature allows it.

An action triggered while it isn't available is ignored. If it was a channel point redemption, the points are refunded.

## `obs.toml`

```toml
enabled = true
host = "127.0.0.1"
port = 4455
reconnect_seconds = 2
reconnect_max_seconds = 30
```

Put the password in `config/obs.local.toml`, not in `obs.toml`:

```toml
password = "the password from OBS"
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `enabled` | boolean | `true` | `false`: don't connect to OBS at all. Scenarios then only change via the [dev console](cli.md#tgame-dev) |
| `host` | text | `"127.0.0.1"` | Computer OBS runs on |
| `port` | number 1–65535 | `4455` | obs-websocket port (OBS: *Tools → WebSocket Server Settings*) |
| `password` | text, or omit | none | obs-websocket password, if authentication is enabled in OBS. It never appears in logs |
| `reconnect_seconds` | number ≥ 0.1 | `2` | Wait before the first reconnect attempt after OBS became unreachable. The wait doubles after each failed attempt (with a little randomness) |
| `reconnect_max_seconds` | number ≥ 0.1 | `30` | Longest wait between reconnect attempts |
| `overlay_source` | text | `"Game overlay"` | Name of the Browser Source that the [setup page](manager.md#guided-setup) adds to OBS. If the name is taken, it gets a number. Those of [feature overlays](overlay.md#feature-overlays) have their title behind it: `Game overlay - <title>` |

## `twitch.toml`

Setup, first login and testing are described in [Twitch](twitch.md).

```toml
enabled = false
command_prefix = "!"
token_file = "data/twitch-token.json"
pending_redemptions = "process"
reconnect_seconds = 2
reconnect_max_seconds = 60
```

Turn it on in `config/twitch.local.toml`:

```toml
enabled = true
client_id = "your app's client ID"
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `enabled` | boolean | `false` | Connect to Twitch. Needs `client_id` |
| `client_id` | text, or omit | none | Client ID of your Twitch application (client type *Public*); see [Twitch](twitch.md#1-register-a-twitch-application-once) |
| `command_prefix` | text, 1–5 characters | `"!"` | What chat commands start with |
| `token_file` | path | `"data/twitch-token.json"` | Where the login is stored. Relative to the **current directory**. Contains a secret: keep it out of git |
| `state_file` | path | `"data/twitch.sqlite3"` | Small database remembering which redemptions were handled and which rewards belong to which action, so nothing is handled twice across restarts. Relative to the **current directory** |
| `pending_redemptions` | `"process"`, `"refund"` or `"ignore"` | `"process"` | What to do with redemptions of the game's rewards found waiting in the Twitch queue that the game never received (redeemed while it was down or disconnected). See [Twitch → Redemptions are handled exactly once](twitch.md#redemptions-are-handled-exactly-once) |
| `redemption_history_days` | number ≥ 1 | `30` | How long finished redemptions are remembered in `state_file` |
| `reconnect_seconds` | number ≥ 0.1 | `2` | Wait before the first reconnect attempt when Twitch can't be reached. The wait doubles after each failed attempt |
| `reconnect_max_seconds` | number ≥ 0.1 | `60` | Longest wait between reconnect attempts |
| `auth_url` | URL | `"https://id.twitch.tv/oauth2"` | Twitch login server. Only change for testing |
| `api_url` | URL | `"https://api.twitch.tv/helix"` | Twitch API. Only change for testing |
| `eventsub_url` | URL | `"wss://eventsub.wss.twitch.tv/ws"` | Where events come from. Set to the [Twitch CLI](twitch.md#testing-without-the-real-channel-twitch-cli) mock server for testing |
| `eventsub_subscriptions_url` | URL, or omit | `<api_url>/eventsub/subscriptions` | Where event subscriptions are created. Set together with `eventsub_url` when testing with the Twitch CLI |

## `overlay.toml`

```toml
host = "127.0.0.1"
port = 8090
assets_override_dir = "assets"
# theme_css = "assets/theme.css"
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `host` | text | `"127.0.0.1"` | Network address the overlay server listens on. `127.0.0.1` means only this computer can reach it, which is what OBS on the same machine needs. Use `"0.0.0.0"` only if OBS runs on another computer |
| `port` | number | `8090` | Port of the overlay page: `http://<host>:<port>/`. `0` picks any free port (mainly for tests) |
| `assets_override_dir` | path or omit | `"assets"` | Folder whose files replace feature assets; see [Overlay → Overriding assets](overlay.md#overriding-assets). Relative paths are relative to the **current directory** when starting `tgame`, not to the config folder |
| `theme_css` | path or omit | omitted | A stylesheet the overlay page loads after the shared theme, to change the look of every cue at once (usually by setting `--tg-*` colours); see [Overlay → Theme](overlay.md#theme). Relative to the current directory like `assets_override_dir`. Read on every page load, so edits show after reloading the Browser Source |
| `test_cue` | table | see below | What the test on the [setup page](manager.md#guided-setup) shows: a `template` and `duration_ms`, like a [feature's cue](#cuescue). Default: `{ template = "cues/test.html", duration_ms = 6000 }`. The template is replaced by the file `assets/overlay/cues/test.html` |
| `countdown_cue` | table | see below | The [countdown](overlay.md#trying-it-the-countdown) for trying live cues: a `script` and `buffer_ms`, like a [feature's live cue](#live_cueslive-cue). Default: `{ script = "cues/countdown.js", buffer_ms = 500 }`. The script is replaced by the file `assets/overlay/cues/countdown.js` |
| `demo_overlay` | table | see below | The [demo](overlay.md#trying-it-the-demo) for trying feature overlays and stages, set like a [feature's overlay](#overlaysoverlay). Default: `{ script = "overlays/demo.js", stage = "main", buffer_ms = 500 }`. The script is replaced by the file `assets/overlay/overlays/demo.js` |

## `web.toml`

The [player page](player-page.md), where viewers log in with Twitch and use what features offer them (the cards feature: characters, loadouts, inventory).

```toml
host = "127.0.0.1"
port = 8092
login = "device_code"
dev_login = false
assets_override_dir = "assets"
```

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `enabled` | `true`/`false` | `true` | Serve the player page |
| `host` | text | `"127.0.0.1"` | Network address. `127.0.0.1`: this computer only. `"0.0.0.0"`: also phones and other computers in your network (LAN). The page is plain HTTP, so only open it to a network you trust; see [Player page → Security](player-page.md#security) |
| `port` | number | `8092` | Port of the player page: `http://<host>:<port>/`. `0` picks any free port (mainly for tests) |
| `public_url` | URL, `""` or omit | omitted | The address viewers open the page at, e.g. `"https://game.example.com"` ([on the internet](internet.md)) or `"http://192.168.1.5:8092"` (your network); links in chat (such as the cards feature's `!inventory`) start with it. Only scheme, host and port, no path. When omitted, links are built from `host` and `port`, with `localhost` for `127.0.0.1` and `0.0.0.0`, which only works on this computer. Set it when `host` is `"0.0.0.0"`. The page answers to this name, but it doesn't open the page to anyone: `host` or a tunnel does. An HTTPS address counts as being on the internet, see [Security](player-page.md#security) |
| `login` | `"device_code"` or `"redirect"` | `"device_code"` | How viewers log in with Twitch; see [Player page → Logging in](player-page.md#logging-in). Both need `client_id` in [`twitch.toml`](#twitchtoml) |
| `dev_login` | `true`/`false` | `false` | Log in by typing any name, without Twitch, for testing. Viewers get the id `dev-<name>`, like in the [dev console](cli.md). Never enable it while others can reach the page; refused together with an HTTPS `public_url` |
| `cookie_prefix` | text | `"tgame"` | Start of the login cookies' names (letters, digits and `_`). Browsers share cookies between all ports of a computer, so two games on one computer need different ones. Changing it logs everyone out |
| `session_days` | number ≥ 1 | `30` | How long a login lasts |
| `operator_link_seconds` | number, 5 to 3600 | `60` | How long a link from the manager to the admin area can be used (once); see [Opened from the manager](player-page.md#opened-from-the-manager) |
| `operator_hours` | number ≥ 1 | `12` | How long the browser on this computer stays signed in to the admin area after such a link |
| `assets_override_dir` | path or omit | `"assets"` | Folder whose files replace feature assets; see [Overlay → Overriding assets](overlay.md#overriding-assets). The same folder as [`overlay.toml`](#overlaytoml). Relative paths are relative to the **current directory** when starting `tgame`, not to the config folder |
| `admins` | list of texts | `[]` | Twitch logins (any case) who may use the [admin area](player-page.md#admin-area), besides the broadcaster, who always may. Dev logins count only when listed as `dev-<name>`. A renamed Twitch account loses access until you update its login here |
| `admin_from_internet` | `true`/`false` | `false` | Offer the admin area at an HTTPS `public_url` too. When off, admins use it on this computer or in your network only |
| `theme` | text or omit | omitted (shipped file: `"default"`) | Key of the theme for viewers who haven't chosen one. Omitted: the standard look |
| `themes` | tables | none (shipped file: `default`, `night`, `winter`) | The looks viewers can choose from; without any, the page offers no choice. See below |
| `seasons` | list of tables | none (shipped file: `winter`, 1 December to 6 January) | Days on which another theme takes the place of `theme`. See below |

### `[themes.<key>]`

What themes are and how to make one: [Player page → Themes](player-page.md#themes).

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `title` | text | required | What viewers choose it by |
| `css` | text or omit | omitted | Its stylesheet: a file in `themes/` in `assets_override_dir`, or one the game ships (`night.css`, `winter.css`). Omitted: the standard look. A file that isn't found also gives the standard look, with a warning in the log |

### `[[seasons]]`

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `theme` | text | required | Key of the theme |
| `first_day`, `last_day` | text, `MM-DD` | required | First and last day (both included), every year, by the clock of the computer the game runs on. A `last_day` before `first_day` is in the next year |

If several seasons include today, the first one counts. A viewer's own choice stays.

## `manager.toml`

```toml
host = "127.0.0.1"
port = 8091
autostart = true

[log]
level = "INFO"
file = "data/logs/tgame.jsonl"
```

Read once when `tgame` starts; changes need a restart of `tgame` itself. If this file is invalid, `tgame` doesn't start at all, because without it there is no UI to show the error in.

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `host` | text | `"127.0.0.1"` | Network address of the [manager UI](manager.md). Keep `127.0.0.1` (only this computer); see [Manager → Security](manager.md#security) before changing it |
| `port` | number | `8091` | Port of the manager UI: `http://<host>:<port>/` |
| `open_browser` | `"setup"`, `"always"` or `"never"` | `"setup"` | Open the manager UI in the browser when `tgame run` starts. `"setup"`: only until the [guided setup](manager.md#guided-setup) was finished or dismissed |
| `autostart` | `true`/`false` | `true` | Start all services when `tgame` starts. With `false`, the manager starts with every service stopped; press **Start** in the UI |
| `history_size` | number 10–100000 | `500` | How many bus messages and log lines the manager keeps for pages that are opened later |
| `log` | table | see below | Where log lines go; see [Command line → Logs](cli.md#logs) |
| `sandbox` | table | see below | The second instance started by [`tgame sandbox`](cli.md#tgame-sandbox) |

`[log]`:

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `level` | `"DEBUG"`, `"INFO"`, `"WARNING"` or `"ERROR"` | `"INFO"` | Lowest level shown in the terminal. `tgame -v` shows `DEBUG` regardless |
| `file` | path, or `""` | `"data/logs/tgame.jsonl"` | Log file with one JSON object per line. Relative to the **current directory**. `""` turns the file off |
| `file_level` | like `level` | `"DEBUG"` | Lowest level written to the file |
| `file_max_mb` | number > 0 | `5` | When the file reaches this size it is renamed to `tgame.jsonl.1` (older ones move up) and a new one is started |
| `file_backups` | number ≥ 0 | `3` | How many of those old files are kept |

`[sandbox]`, for [`tgame sandbox`](cli.md#tgame-sandbox):

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `manager_port` | number | `8191` | Port of its manager UI. `0` picks any free port, here and below |
| `overlay_port` | number | `8190` | Port of its overlay page |
| `web_port` | number | `8192` | Port of its player page |
| `admin` | text | `"Admin"` | Name of the admin its login box offers (letters, digits and `_`, up to 25) |

## Feature files

`config/features/<feature>.toml` has the same sections for every feature. Each feature's own README lists what its sections contain.

```toml
[settings]            # the feature's own settings, see its README
...

[actions.<action>]    # one table per action
enabled = true
triggers = [ ... ]

[cues.<cue>]          # one table per overlay cue
template = "cues/something.html"
duration_ms = 4000

[live_cues.<live cue>]  # one table per live cue
script = "cues/something.js"
buffer_ms = 500

[overlays.<overlay>]  # one table per overlay of its own
script = "overlays/something.js"
stage = "main"
```

The file only needs the values you want to change; everything else comes from the feature's `defaults.toml`.

### `[settings]`

Feature-specific; documented in each feature's README.

### `[actions.<action>]`

An action is something a viewer can do, like opening a pack. The action's logic is code in the feature. **How** viewers trigger it is configured here.

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `enabled` | boolean | `true` | `false` turns the action off completely: triggering it is ignored |
| `triggers` | list of triggers | `[]` | Ways to start the action; see below. Replaces the default list as a whole |

Triggers take effect while the action is available in the active scenario and the [Twitch gateway](twitch.md) is enabled. The [dev console](cli.md#tgame-dev) can trigger any action without them.

**Trigger: channel point reward.** `kind = "channel_points"`

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `title` | text, 1–45 characters | required | Name of the reward as viewers see it. Must be unique among the channel's rewards. The game recognizes its rewards by title, see [Twitch](twitch.md#how-rewards-are-managed) |
| `cost` | number ≥ 1 | required | Price in channel points |
| `prompt` | text, ≤ 200 characters | `""` | Description shown with the reward |
| `requires_input` | boolean | `false` | Whether the viewer must type a text when redeeming |
| `cooldown_seconds` | number ≥ 1, or omit | none | Global cooldown after each redemption |
| `background_color` | `"#RRGGBB"`, or omit | Twitch default | Reward color |
| `args` | table of texts | `{}` | Passed to the action; see [Trigger args](#trigger-args) |

**Trigger: chat command.** `kind = "chat_command"`

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `command` | text: lowercase letters, digits, `_` | required | The command without its prefix: `inventory` reacts to `!inventory` (and `!Inventory`). Text after the command is passed to the action as input |
| `args` | table of texts | `{}` | Passed to the action; see [Trigger args](#trigger-args) |

Example with both kinds:

```toml
[actions.show_inventory]
triggers = [
  { kind = "channel_points", title = "Show my cards", cost = 10, cooldown_seconds = 30 },
  { kind = "chat_command", command = "inventory" },
]
```

#### Trigger args

Every trigger can carry `args`, a table of texts that the action receives along with the viewer. This lets one action have several triggers that do slightly different things. Which args an action understands is in its feature's documentation. Example: the cards feature's `open_pack` action opens the pack named by `args.pack`, so each pack is its own reward (its [Card catalog page](../../features/cards/docs/admin-area.md#card-catalog-editor) can write these for you):

```toml
[actions.open_pack]
triggers = [
  { kind = "channel_points", title = "Open Starter Pack", cost = 300, args = { pack = "western/starter" } },
  { kind = "channel_points", title = "Open Armory Pack", cost = 1000, args = { pack = "western/armory" } },
]
```

### `[cues.<cue>]`

A cue is a named piece of overlay presentation that a feature can show. See [Overlay](overlay.md) for how templates work.

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `template` | path | required | HTML template, relative to the feature's assets folder (overridable, see [Overlay](overlay.md#overriding-assets)) |
| `duration_ms` | number ≥ 0 | `4000` | How long the cue stays on screen, in milliseconds. Keep it in step with any fade-out animation in the template. A feature may replace it each time it plays the cue (e.g. when the length depends on the number of cards); its documentation says so |

### `[live_cues.<live cue>]`

A live cue changes while it is shown, until the feature ends it. See [Overlay → Live cues](overlay.md#live-cues) for how scripts work.

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `script` | path ending in `.js` or `.mjs` | required | JavaScript module that draws it, relative to the feature's assets folder (overridable, see [Overlay](overlay.md#overriding-assets)) |
| `buffer_ms` | number ≥ 0 | `500` | How far the overlay stays behind, in milliseconds. More makes it smoother if updates arrive irregularly |

### `[overlays.<overlay>]`

An overlay of the feature's own: a page and a Browser Source of its own, `http://127.0.0.1:8090/o/<feature>/<overlay>`. See [Overlay → Feature overlays](overlay.md#feature-overlays).

| Key | Type | Default | Meaning |
|-----|------|---------|---------|
| `script` | path ending in `.js` or `.mjs` | required | JavaScript module that draws it, relative to the feature's assets folder (overridable, see [Overlay](overlay.md#overriding-assets)) |
| `title` | text or omit | `<feature>: <overlay>` | What the manager calls it, and its Browser Source in OBS |
| `stage` | text: lowercase letters, digits, `_`, `-` | `"main"` | The [stage](overlay.md#stages) it is on. Overlays on the same stage take turns; give one that has a place of its own on your stream a stage of its own |
| `buffer_ms` | number ≥ 0 | `500` | How far the page stays behind, in milliseconds, as for live cues |
