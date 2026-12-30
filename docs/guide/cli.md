# Command line: `tgame`

```
uv run tgame [check|run|dev] [--config DIR] [-v]
uv run tgame sandbox [--real-data] [--config DIR] [-v]
uv run tgame config export|import ... [--config DIR]
uv run tgame --version
```

Without a command, `tgame` means `tgame run`.

| Option | Default | Meaning |
|--------|---------|---------|
| `--config DIR` | `config` | Folder with the configuration files, relative to the current directory |
| `-v`, `--verbose` | off | Debug logging (very chatty) |
| `--version` | | Print the [version](#version) and exit |

| Exit code | Meaning |
|-----------|---------|
| `0` | Finished normally (Ctrl+C or `quit` included) |
| `1` | The manager UI couldn't start, usually because its port is taken (another `tgame` running?) |
| `2` | Invalid configuration: everything for `check`; only `manager.toml` for `run` and `dev`; what the demo or copied data needs for `sandbox`. For `config`: the export or import was refused |

## Version

`tgame --version` and `tgame check` print the version of the game; `run` and `dev` log it when they start (`tgame 0.5.0`). It comes from the git tags of your clone:

| Version | Meaning |
|---------|---------|
| `0.5.0` | Exactly this [release](https://github.com/simonkuhlo/twitch-game-project/releases) |
| `0.5.0-3-gabc1234` | Three commits after release 0.5.0, at commit `abc1234` |
| `0.1.0-gabc1234` | Commit `abc1234`; the clone has no release tags (get them with `git fetch --tags`) |
| `0.1.0` | Not a git clone, or git isn't installed: only the version written in the package, which doesn't change with releases |

Settings you changed don't show up in it. How releases are made: [Releases](../dev/workflow.md#releases).

## Shortcuts (Windows)

The scripts in [`scripts/`](../../scripts/) start the most common commands with a double-click in Explorer. They also work from a terminal, in any folder:

| Script | Same as | The window stays open |
|--------|---------|-----------------------|
| `scripts\run.cmd` | `uv run tgame run` | If it ended with an error |
| `scripts\dev.cmd` | `uv run tgame dev` | If it ended with an error |
| `scripts\check.cmd` | `uv run tgame check` | Always, so you can read the result |

- Options are passed on, e.g. `scripts\dev.cmd -v`. Relative paths such as `--config DIR` start at the project folder.
- They use `python -m uv` if `uv` isn't on your PATH.
- After Ctrl+C, Windows may ask *Terminate batch job (Y/N)?*. The game has already stopped by then; either answer is fine. `quit` in the dev console avoids the question.
- For an icon on the desktop, right-click a script → *Show more options* → *Send to* → *Desktop (create shortcut)*.

## `tgame check`

Validates the whole configuration and prints the [version](#version), the enabled features, their enabled actions, the scenarios, the services and the [player page](player-page.md) address, then exits. Use it after editing config files. Invalid configuration prints the error and exits with code 2.

## `tgame run`

The single entry point for normal use. Starts the [manager UI](manager.md) at http://127.0.0.1:8091/, which then starts all services (unless `autostart = false` in [`manager.toml`](configuration.md#managertoml)). Runs until you press **Ctrl+C**; then every service is stopped cleanly, in reverse start order.

If the configuration is invalid, `run` doesn't exit: the manager keeps running, logs the error and shows it in the UI, where you can fix it and press **Start**. Only an invalid `manager.toml` stops `tgame` right away (exit code 2).

Until the [guided setup](manager.md#guided-setup) was finished or dismissed, it also opens the manager UI in your browser (setting `open_browser` in [`manager.toml`](configuration.md#managertoml)). `tgame dev` doesn't.

## `tgame dev`

Like `run` (manager UI included), plus an interactive console for triggering actions by hand. The console always works on the current system, also after you restart it from the UI. Log lines and the `>` prompt share the terminal, so the prompt may appear between log lines; just keep typing.

| Console command | Effect |
|-----------------|--------|
| `<action> [viewer] [key=value...] [input...]` | Trigger an action as if a viewer did it |
| `scene <name>` | Pretend OBS switched to scene `<name>` (spaces allowed), then show the status |
| `countdown [seconds]` | Show a [countdown](overlay.md#trying-it-the-countdown) in the overlay (30 seconds if omitted), to try live cues |
| `countdown pause`, `continue` or `end` | Pause it, let it go on, or remove it |
| `demo [seconds]` | Show a countdown on the [demo overlay](overlay.md#trying-it-the-demo) (10 seconds if omitted), to try feature overlays and stages. Several take turns |
| `demo pause`, `continue` or `end` | Pause the one that is shown, let it go on, or end it |
| `status` | Show the active scenario and the actions available in it |
| `actions` | List all enabled actions, available or not |
| `help` | Show the command list |
| `quit` or `exit` | Stop everything (Ctrl+C works too) |

Triggering an action:

- `<action>` is the full action key (`cards.open_pack`) or any unique suffix of it (`open_pack`).
- `[viewer]` is the viewer's name. It is used as their display name; the login is the lowercase version. If omitted, `dev_viewer` is used.
- `key=value` words right after the viewer name become the trigger's [args](configuration.md#trigger-args), e.g. `pack=western/starter`. Without any, the args of the action's first configured trigger are used.
- Everything after that is passed to the action as the viewer's text input (for actions that take input, like a channel point reward with *requires input*).

Actions only run if the active scenario offers them and their feature hasn't switched them off for now; see [scenarios](configuration.md#scenariostoml). Without OBS, use `scene` first:

```
> scene Lobby
Scenario 'lobby': cards.open_pack, cards.show_inventory, cards.show_loadout, ...
> open_pack Alice
```

More examples:

```
> open_pack
> open_pack Alice pack=western/tricks
> cards.open_pack Bob pack=western/starter some text the viewer typed
```

Chat messages that actions send (e.g. the `!inventory` reply) are printed as `[chat] ...`, whether or not Twitch is connected. Characters the terminal can't show (emoji on some Windows code pages, or when the output is piped) are printed as escapes like `\u2694`:

```
> show_inventory Alice
[chat] Alice, manage your cards here: http://localhost:8092/f/cards/
```

Actions triggered here are marked with source `dev`. They never have a redemption id, so nothing is fulfilled or refunded on Twitch.

## `tgame sandbox`

Starts a second instance next to a running game, to look at the pages with realistic data or to try something out. It doesn't touch your configuration, data, Twitch rewards or OBS. Runs until **Ctrl+C** and then deletes everything it stored.

```
uv run tgame sandbox [--real-data]
```

```
Sandbox: a second instance with its own data, without Twitch and OBS.
  Overlay:      http://localhost:8190/
  Player page:  http://localhost:8192/
  Manager:      http://localhost:8191/
  Admin area:   http://localhost:8192/admin  (click "Continue as Admin")
Ctrl+C stops it and deletes its data.
```

It prints the addresses and never opens a browser. The login box offers *Continue as Admin*; any other name works too, e.g. `Alice`, one of the demo players.

| | Without option | `--real-data` |
|--|--|--|
| Features' data | Demo data the features bring, e.g. the cards feature's [demo cards and players](../../features/cards/docs/development.md#demo-data) | A copy of the databases and files of the enabled features, also while the game is running |
| Features' settings | The demo's; otherwise the defaults | A copy of yours (`config/features/`) |
| Other settings | A copy of yours | A copy of yours |

What it doesn't take over from your game:

- **`*.local.toml` files and `TGAME_*` variables** are ignored, so no passwords get in. Only to find your data, `--real-data` reads them.
- **Logins**: neither the Twitch login nor the player page's sessions are copied.
- **Fixed values**: its own ports, only this computer (`127.0.0.1`), no `public_url`, Twitch and OBS off, dev login on, no log file. The settings page can't change them, and the guided setup refuses to connect OBS or Twitch.

Everything else can be changed freely, also on the settings page: it only changes the copy. Ports and the admin's name are set in [`[sandbox]`](configuration.md#managertoml) in `manager.toml`. If the sandbox is killed instead of stopped, its folder `tgame-sandbox-…` stays in the system's temporary folder; it can be deleted. After `--real-data` it contains player names.

For developers, with a tour of the pages: [Working with the sandbox](../dev/sandbox.md).

## `tgame config`

Exports settings to a file and imports such a file, like *Export* and *Import* on the manager's [Settings page](manager.md#export-and-import) (same file format, same modes, same checks). It works on the config files only and needs nothing else running; a running system applies an import after a restart.

```
uv run tgame config export SECTION [--full] [-o FILE]
uv run tgame config export --all [--full] [-o FILE]
uv run tgame config import FILE --mode add|override|replace [--section SECTION] [--dry-run]
```

| Option | Meaning |
|--------|---------|
| `SECTION` | A settings page: `app`, `scenarios`, `overlay`, `web`, `obs`, `twitch`, `features/<key>`, `manager` |
| `--all` | Every page in one file |
| `--full` | All effective values, not only those that differ from the defaults |
| `-o FILE` | Write the export to `FILE` instead of printing it |
| `--mode` | `add`, `override` or `replace`; see [the modes](manager.md#export-and-import) |
| `--section SECTION` | Page to import into. Without it, the page the file was exported from (or all pages, for an `--all` export). Needed for a file without `tgame_export` line |
| `--dry-run` | Print what would change, write nothing |

An import prints the changed keys per page (`obs: port`) and warnings, then saves; the whole system is checked first, as for a save in the UI, and if that fails nothing is written. Exit code `2` with the reason (and the invalid keys) when the file is refused.

```
> uv run tgame config export features/cards -o cards.toml
> uv run tgame config import cards.toml --mode add --dry-run
features/cards: settings.collections
```

## Feature commands

Features can bring their own commands, run with `uv run <command>`. They read the configuration and data folders and need nothing else running:

| Command | Feature | What it does |
|---------|---------|--------------|
| `tgame-combat-lab` | cards | Opens a page to design what the duel replay looks like and export it for the game; see [cards → Combat lab](../../features/cards/docs/cues.md#combat-lab). Windows shortcut: `features\cards\scripts\combat-lab.cmd` |
| `tgame-duel` | cards | Simulates duels between two loadouts and prints the timeline or win rates; see [cards → `tgame-duel`](../../features/cards/docs/combat.md#dev-command-tgame-duel) |

## Logs

Log lines look like this:

```
12:37:07 INFO    tg_game.host: Alice triggered cards.open_pack  service=game action=cards.open_pack viewer=alice redemption=0b5c...
```

That is: time, level, the module that logged, the message, and **fields**: `key=value` pairs saying what the line is about. Every line logged by a service carries `service=<name>`; while an action runs, all lines (also the feature's) carry `action`, `viewer` and, for channel points, `redemption`. So searching for one redemption id finds everything that happened to it.

The same lines, including `DEBUG`, also go to a **log file**, `data/logs/tgame.jsonl` by default, as one JSON object per line:

```json
{"time": "2026-12-18T11:37:07.512+00:00", "level": "INFO", "logger": "tg_game.host", "message": "Alice triggered cards.open_pack", "fields": {"service": "game", "action": "cards.open_pack", "viewer": "alice"}}
```

Tools can filter it, e.g. in PowerShell: `Get-Content data/logs/tgame.jsonl | ConvertFrom-Json | Where-Object { $_.fields.service -eq "twitch" }`. The file is rotated at 5 MB, keeping 3 old ones. Levels, path and rotation are set in [`manager.toml`'s `[log]`](configuration.md#managertoml).

Useful messages:

| Message | Meaning |
|---------|---------|
| `tgame <version>` | The [version](#version) that is starting |
| `Manager UI at http://...` | The manager UI's address |
| `Configuration is invalid, nothing started` | The error follows; fix it, then press **Start** in the manager UI |
| `Saved <section>: <keys>` | Settings were saved from the manager UI; they apply after a restart |
| `Imported settings into <sections>` | A file of all pages was imported in the manager UI; applies after a restart |
| `Stopping the system: <reason>` / `Restarting the system: <reason>` | Why all services are about to stop: `Ctrl+C`, `quit in the dev console`, `the dev console's input ended`, `Stop in the manager UI` or `Restart in the manager UI`, `the setup saved <section>`, `the setup needs the <name> service`, `requested by <admin>` (a restart from the admin area), or the error that ended `tgame`. If the log ends without this line, `tgame` was killed, e.g. by closing its window |
| `Service <name>: running` (or `stopping`, `stopped`, `failed`) | Service lifecycle |
| `Service <name> failed` | A service crashed; the traceback follows. The other services keep running |
| `Game host ready with actions: ...` | Features are set up; these actions can be triggered |
| `Overlay at http://...` | The overlay page's address |
| `Cue ... played, but no overlay page is connected` | Nobody would see it: open the overlay page or check the OBS Browser Source |
| `Ignoring unknown or disabled action ...` | The action key is wrong, or the action is disabled in config |
| `Ignoring ...: not available in scenario ...` | The action isn't part of the active scenario (or no scenario is active) |
| `Ignoring ...: switched off by its feature` | The scenario offers the action, but its feature allows it only at certain times. A channel point redemption is refunded |
| `... is switched on` (or `off`) | A feature made one of its actions available, or not |
| `Scene '...' activates scenario ...` | The scenario changed because of a scene switch |
| `Connected to OBS` / `OBS scene: ...` | OBS connection; see [OBS](obs.md#problems) |
| `Lost connection to ...` / `Can't connect to ...` / `Reconnected to ... after ...` | A connection to OBS or Twitch went down or came back. Retried with backoff; see [OBS](obs.md#obs-not-running) and [Twitch](twitch.md#connection-problems) |
| `Handler of ... failed` | An action crashed; the traceback follows. A channel point redemption is refunded |
| `No configured cue ...` | A feature asked for a cue that has no `[cues.*]` entry |
| `No configured live cue ...` | A feature started a live cue that has no `[live_cues.*]` entry |
| `The script ... of the live cue ... is missing` | There is no such file in the feature's assets or the override folder, so the cue isn't shown |
| `The script ... of the overlay ... is missing` | The same for a [feature overlay](overlay.md#feature-overlays): its page stays empty |
| `'...' started, but no page of the overlay ... is open` | A feature shows something on an overlay of its own that nobody sees: add it to OBS (guided setup), or check its Browser Source |
| `... ended early: ...` | A show was cancelled on the dashboard, or its [stage](overlay.md#stages) wasn't free in time. A channel point redemption is refunded |
| `An overlay page can't keep up; disconnecting it` | The page hangs, e.g. because OBS is overloaded. It connects again by itself |

`uvicorn.error` is the name of the web server's general logger (overlay and manager UI); its messages are not necessarily errors.

The same log lines appear in the manager UI's *Log* tab.
