# Command line: `tgame`

```
uv run tgame {check,run,dev} [--config DIR] [-v]
```

| Option | Default | Meaning |
|--------|---------|---------|
| `--config DIR` | `config` | Folder with the configuration files, relative to the current directory |
| `-v`, `--verbose` | off | Debug logging (very chatty) |

All commands first load and validate the whole configuration. If it is invalid, the error is printed and the command exits with **exit code 2** without starting anything.

## `tgame check`

Validates the configuration and prints the enabled features, their enabled actions, the scenarios and the services, then exits. Use it after editing config files.

## `tgame run`

Starts all services and runs until you press **Ctrl+C**. On Ctrl+C every service is stopped cleanly, in reverse start order.

## `tgame dev`

Like `run`, plus an interactive console for triggering actions by hand. Log lines and the `>` prompt share the terminal, so the prompt may appear between log lines; just keep typing.

| Console command | Effect |
|-----------------|--------|
| `<action> [viewer] [input...]` | Trigger an action as if a viewer did it |
| `scene <name>` | Pretend OBS switched to scene `<name>` (spaces allowed), then show the status |
| `status` | Show the active scenario and the actions available in it |
| `actions` | List all enabled actions, available or not |
| `help` | Show the command list |
| `quit` or `exit` | Stop everything (Ctrl+C works too) |

Triggering an action:

- `<action>` is the full action key (`looter.open_chest`) or any unique suffix of it (`open_chest`).
- `[viewer]` is the viewer's name. It is used as their display name; the login is the lowercase version. If omitted, `dev_viewer` is used.
- Everything after the viewer name is passed to the action as the viewer's text input (for actions that take input, like a channel point reward with *requires input*).

Actions only run if the active scenario offers them; see [scenarios](configuration.md#scenariostoml). Without OBS, use `scene` first:

```
> scene Lobby
Scenario 'lobby': looter.open_chest, looter.show_inventory
> open_chest Alice
```

More examples:

```
> open_chest
> open_chest Alice
> looter.open_chest Bob some text the viewer typed
```

Chat messages that actions send (e.g. the `!inventory` reply) are printed as `[chat] ...`, whether or not Twitch is connected:

```
> show_inventory Alice
[chat] Alice's inventory: Dragon Scale, 2x Rusty Dagger
```

Actions triggered here are marked with source `dev`. They never have a redemption id, so nothing is fulfilled or refunded on Twitch.

## Logs

Log lines look like this:

```
12:37:07 INFO    tg_game.host: Alice triggered looter.open_chest
```

That is: time, level, the module that logged, and the message. Useful ones:

| Message | Meaning |
|---------|---------|
| `Service <name>: running` (or `stopping`, `stopped`, `failed`) | Service lifecycle |
| `Service <name> failed` | A service crashed; the traceback follows. The other services keep running |
| `Game host ready with actions: ...` | Features are set up; these actions can be triggered |
| `Overlay at http://...` | The overlay page's address |
| `Cue ... played, but no overlay page is connected` | Nobody would see it: open the overlay page or check the OBS Browser Source |
| `Ignoring unknown or disabled action ...` | The action key is wrong, or the action is disabled in config |
| `Ignoring ...: not available in scenario ...` | The action isn't part of the active scenario (or no scenario is active) |
| `Scene '...' activates scenario ...` | The scenario changed because of a scene switch |
| `Connected to OBS` / `OBS scene: ...` / `OBS not reachable` | OBS connection; see [OBS](obs.md#problems) |
| `No configured cue ...` | A feature asked for a cue that has no `[cues.*]` entry |

`uvicorn.error` is the name of the web server's general logger; its messages are not necessarily errors.
