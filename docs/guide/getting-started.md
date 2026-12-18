# Getting started

## Requirements

- Windows, macOS or Linux
- Python 3.14
- [uv](https://docs.astral.sh/uv/), the package manager. Install it with `python -m pip install uv`. If the `uv` command isn't on your PATH afterwards, write `python -m uv` wherever these docs say `uv`.
- OBS Studio 28 or newer (only needed to show the overlay on stream)

## Install

From the project folder:

```powershell
uv sync
```

This creates a `.venv` folder with all packages of the project, including every installed feature and the `tgame` command. Run `uv sync` again whenever dependencies change, e.g. after pulling new code.

## Check the configuration

```powershell
uv run tgame check
```

Expected output:

```
Configuration OK
Features: looter
Actions:  looter.open_chest
Services: game, overlay
```

If something is wrong, you get a message naming the file and key instead; see [Configuration → Errors](configuration.md#errors).

## First run with the dev console

```powershell
uv run tgame dev
```

1. Open http://127.0.0.1:8090/?debug in a browser. `?debug` adds a checkerboard background, so you can see what would otherwise be transparent.
2. In the console, type `open_chest Alice` and press Enter.
3. A "Alice opened a chest!" cue appears at the bottom of the page for 5 seconds.

Type `quit` or press Ctrl+C to stop. See [Command line](cli.md) for all commands.

> Until the Twitch integration exists (milestone 3), the dev console is the only way to trigger actions.

## Add the overlay to OBS

1. Start the system: `uv run tgame run` (or `dev`).
2. In OBS, in the scene where the overlay should appear, click **+** under *Sources* → **Browser**.
3. Set:
   - **URL:** `http://127.0.0.1:8090/` (without `?debug`, so the background stays transparent)
   - **Width / Height:** your canvas size, e.g. 1920 × 1080
4. Leave *Shutdown source when not visible* off, so the page stays connected when you switch scenes.

The page reconnects on its own if the system is restarted, so you don't need to refresh the source in OBS.

The port and address come from `config/overlay.toml`; see [Configuration](configuration.md#overlaytoml).

## Next steps

- Change texts, costs and timings: [Configuration](configuration.md)
- Change how cues look: [Overlay](overlay.md)
- What the looter does: [looter feature](../../features/looter/README.md)
