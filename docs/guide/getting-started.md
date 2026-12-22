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
Features: cards
Actions:  cards.open_pack, cards.show_collection, cards.show_loadout, cards.duel, cards.accept_duel, cards.decline_duel, cards.duel_stats, cards.duel_leaderboard
Scenarios: lobby
Services: game, overlay, obs
Player page: http://localhost:8092/
```

If something is wrong, you get a message naming the file and key instead; see [Configuration → Errors](configuration.md#errors).

## Start it

```powershell
uv run tgame
```

This starts the **manager UI** at http://127.0.0.1:8091/ and all services. Open it in a browser: it shows each service's state, every event live, and the settings. See [Manager UI](manager.md). Press Ctrl+C in the terminal to stop.

## First run with the dev console

```powershell
uv run tgame dev
```

`dev` is the same as `tgame` plus a console for triggering actions by hand.

1. Open http://127.0.0.1:8090/?debug in a browser. `?debug` adds a checkerboard background, so you can see what would otherwise be transparent.
2. Activate the lobby scenario. If OBS is running with obs-websocket ([setup](obs.md)), switch to a scene listed in `config/scenarios.toml`. Otherwise type `scene Lobby` in the console.
3. Type `open_pack Alice pack=pack_weapons` and press Enter.
4. An "Alice opened the Weapons Pack!" cue appears at the bottom of the page for 6 seconds, revealing two or three random weapon cards, framed in their rarity's color.
5. Type `show_collection Alice`. The console prints the reply that would go to chat: `[chat] Alice, manage your cards here: http://localhost:8092/f/cards/`. `show_loadout Alice` shows that the cards were equipped on Alice's character. Everything is kept in `data/cards.sqlite3` and survives restarts.

Packs only open while a scenario that includes the cards feature is active. That's the point of scenarios.

Type `quit` or press Ctrl+C to stop. See [Command line](cli.md) for all commands. Meanwhile, the manager UI's *Events* tab shows each step as a message: `ActionTriggered`, `PlayCue`, `SendChatMessage`.

The dev console works without Twitch. To let viewers trigger actions with channel points and chat commands, [connect Twitch](twitch.md).

### The player page

Open http://localhost:8092/. Viewers log in here with Twitch to pick a character and equip their cards. To try it without Twitch, create `config/web.local.toml` with `dev_login = true`, restart, and log in as `Alice`: you see the cards Alice got from the packs opened above, and can change her loadout. See [Player page](player-page.md).

## Add the overlay to OBS

1. Start the system: `uv run tgame` (or `tgame dev`).
2. In OBS, in the scene where the overlay should appear, click **+** under *Sources* → **Browser**.
3. Set:
   - **URL:** `http://127.0.0.1:8090/` (without `?debug`, so the background stays transparent)
   - **Width / Height:** your canvas size, e.g. 1920 × 1080
4. Leave *Shutdown source when not visible* off, so the page stays connected when you switch scenes.

The page reconnects on its own if the system is restarted, so you don't need to refresh the source in OBS.

The port and address come from `config/overlay.toml`; see [Configuration](configuration.md#overlaytoml).

## Connect OBS

To make the game follow your OBS scenes, set up obs-websocket and map your scenes to scenarios: see [OBS](obs.md).

## Connect Twitch

To create channel point rewards and react to redemptions and chat commands, register a Twitch application and log in once: see [Twitch](twitch.md). With Twitch enabled, `tgame check` lists `twitch` among the services.

## Next steps

- Change texts, costs and timings: [Configuration](configuration.md)
- Change how cues look: [Overlay](overlay.md)
- What the card game does: [cards feature](../../features/cards/README.md)
- Let viewers manage their cards: [Player page](player-page.md)
