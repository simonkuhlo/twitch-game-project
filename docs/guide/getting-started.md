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

Expected output (a new installation also warns that the card game is not set up: no cards ship with it):

```
Configuration OK
Version:  0.5.0
Features: cards
Actions:  cards.open_pack, cards.show_inventory, cards.show_loadout, cards.duel, cards.accept_duel, cards.decline_duel, cards.duel_stats, cards.duel_leaderboard, cards.open_boss_fight, cards.join_boss_fight
Scenarios: lobby
Services: game, overlay, obs
Player page: http://localhost:8092/
```

If something is wrong, you get a message naming the file and key instead; see [Configuration → Errors](configuration.md#errors).

## Start it

```powershell
uv run tgame
```

This starts the **manager UI** at http://127.0.0.1:8091/ and all services. On the first start it opens in your browser and leads you through the [guided setup](manager.md#guided-setup): connecting OBS, choosing scenes, adding the overlay, connecting Twitch, setting up the features, and a test. Every step can be skipped; the sections below describe the same by hand. Afterwards the page shows each service's state, every event live, and the settings. See [Manager UI](manager.md). Press Ctrl+C in the terminal to stop.

On Windows you can also double-click `scripts\run.cmd`; see [Shortcuts](cli.md#shortcuts-windows).

## First run with the dev console

```powershell
uv run tgame dev
```

`dev` is the same as `tgame` plus a console for triggering actions by hand.

1. Open http://127.0.0.1:8090/?debug in a browser. `?debug` adds a checkerboard background, so you can see what would otherwise be transparent.
2. Activate the lobby scenario. If OBS is running with obs-websocket ([setup](obs.md)), switch to a scene listed in `config/scenarios.toml`. Otherwise type `scene Lobby` in the console.
3. Type `show_inventory Alice` and press Enter. The console prints the reply that would go to chat: `[chat] The card game isn't set up yet.`

### Your first cards

The game ships without cards. In the manager, click **Setup: Trading card game** (on the dashboard, or in the guided setup's step *Set up the features*). It opens in a new tab, without a login, and leads you through it.

**With a collection someone gave you** (a `.zip` file, see [Sharing collections](../../features/cards/docs/collections.md#sharing-collections)):

1. **Get cards**: choose the file, look at what is in it, *Install*, then *Restart now*. The page goes on by itself.
2. **Make a pack redeemable**: choose a pack, a title and a cost, *Save reward* and *Restart now*. Without Twitch, skip this step.
3. **Open a test pack**: it appears on the overlay page.

**Without one**, make a small collection:

1. Under *Make your own*, open **New collection**: name `Western`, id `western`, *Create*. The **Card catalog** opens.
2. Under **Cards**, create a *Character* and a *Weapon*, and name them.
3. Under **Packs**, choose *New pack*, name it `Starter` (its id becomes `starter`) and *Create* it. It contains one card of any kind.
4. Go back to **Setup: Trading card game** in the menu and *Restart now*. Activate the lobby scenario again, and type `open_pack Alice pack=western/starter` in the console. The cue appears at the bottom of the overlay page for 6 seconds and reveals the card, framed in its rarity's color.
5. `show_inventory Alice` now answers with a link: `[chat] Alice, manage your cards here: http://localhost:8092/f/cards/`. `show_loadout Alice` shows what is equipped on Alice's character. What players own is kept in `data/cards.sqlite3` and survives restarts.
6. To let viewers open the pack with channel points, use the setup's step **Make a pack redeemable**. The reward appears on your channel once [Twitch](twitch.md) is set up.

Packs only open while a scenario that includes the cards feature is active. That's the point of scenarios.

Type `quit` or press Ctrl+C to stop. See [Command line](cli.md) for all commands. Meanwhile, the manager UI's *Events* tab shows each step as a message: `ActionTriggered`, `PlayCue`, `SendChatMessage`.

The dev console works without Twitch. To let viewers trigger actions with channel points and chat commands, [connect Twitch](twitch.md).

### The player page

Open http://localhost:8092/. Viewers log in here with Twitch to pick a character and equip their cards. To try it without Twitch, create `config/web.local.toml` with `dev_login = true`, restart, and log in as `Alice`: you see the cards Alice got from the packs opened above, and can change her loadout. See [Player page](player-page.md).

## Add the overlay to OBS

The [guided setup](manager.md#guided-setup) does this with one click. By hand:

1. Start the system: `uv run tgame` (or `tgame dev`).
2. In OBS, in the scene where the overlay should appear, click **+** under *Sources* → **Browser**.
3. Set:
   - **URL:** `http://127.0.0.1:8090/` (without `?debug`, so the background stays transparent)
   - **Width / Height:** your canvas size, e.g. 1920 × 1080
4. Leave *Shutdown source when not visible* off, so the page stays connected when you switch scenes.

The page reconnects on its own if the system is restarted, so you don't need to refresh the source in OBS.

If a feature has [overlays of its own](overlay.md#feature-overlays), add them the same way, each as a source of its own. The manager's dashboard lists their addresses.

The port and address come from `config/overlay.toml`; see [Configuration](configuration.md#overlaytoml).

## Connect OBS

To make the game follow your OBS scenes, use the [guided setup](manager.md#guided-setup), or set up obs-websocket and map your scenes to scenarios: see [OBS](obs.md).

## Connect Twitch

To create channel point rewards and react to redemptions and chat commands, use the [guided setup](manager.md#guided-setup), or register a Twitch application and log in once by hand: see [Twitch](twitch.md). With Twitch enabled, `tgame check` lists `twitch` among the services.

## Next steps

- Change texts, costs and timings: [Configuration](configuration.md)
- Change how cues look: [Overlay](overlay.md)
- What the card game does: [cards feature](../../features/cards/README.md)
- Let viewers manage their cards: [Player page](player-page.md)
