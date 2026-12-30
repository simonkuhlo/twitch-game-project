# Manager UI

The manager is a web UI for operating the system: start and stop services, watch everything that happens, and edit the settings. It starts with `tgame`:

```powershell
uv run tgame
```

Then open **http://127.0.0.1:8091/**. (`tgame` alone is short for `tgame run`; `tgame dev` starts the manager too, plus the [dev console](cli.md#tgame-dev).)

The manager keeps running while services are stopped, restarted or failing, so the page always works as long as `tgame` runs. If it can't start at all (the port is taken), `tgame` prints why and exits.

Its pages are linked in the header: the **Dashboard** (`/`: services, scenario, events and log), **[Settings](#settings)** (`/settings`) and **[Setup](#guided-setup)** (`/setup`). The header and the banners are the same on all of them. Switching pages doesn't reload: the event log and the log keep what they showed, and the browser's back button works. An address the manager doesn't know shows a short note with a link to the dashboard.

## Guided setup

The *Setup* page (**http://127.0.0.1:8091/setup**) leads through connecting everything, without editing a file. On the first start, `tgame run` opens it in your browser by itself (setting `open_browser` in [`manager.toml`](configuration.md#managertoml)). It appears whenever you open the manager, until you choose **Finish setup** or **Don't show again**. You can always come back: **Setup** in the header, or *Guided setup* in the settings.

| Step | What it does |
|------|--------------|
| **Connect OBS** | Tests the address and password of OBS's WebSocket server. Only if that works, they are saved, the password in the git-ignored `config/obs.local.toml` |
| **Choose scenes** | Lists your OBS scenes: tick those in which viewers can use the game (the scenario's `scenes` in [`scenarios.toml`](configuration.md#scenariostoml)). **Always active** makes the scenario the `fallback` instead, so the game also runs without OBS |
| **Add the overlay** | Adds the overlay to a scene as a Browser Source in the size of your stream. If another scene has it already, the same source is used. Nothing else in OBS is changed. If features have [overlays of their own](overlay.md#feature-overlays), pick which one to add; each becomes a source of its own. Only for OBS on the same computer; the steps by hand are there too |
| **Connect Twitch** | Explains step by step how to register your own Twitch application, with the values to copy. Then switches Twitch on with the client ID of your [Twitch application](twitch.md#1-register-a-twitch-application-once), shows the login code and then who is signed in. Says so if the client ID is wrong, if the application has the wrong type, or if the channel can't have channel point rewards. **Use another account** forgets the login and asks for a new one |
| **Set up the features** | Lists the features that need something from you, and whether they are ready. **Start** opens a feature's own setup in a new tab, in the [admin area](player-page.md#admin-area) of the player page; you are signed in there without Twitch. For the cards feature: [get cards, make a pack redeemable, open a test pack](../../features/cards/README.md#before-anyone-can-play). Needs the player page; not shown if no feature has a setup |
| **Test and finish** | Shows a message on the overlay, so you see that it works, and what is done and what isn't |

- **Every step can be skipped**, and done in any order.
- **A check mark shows what works right now**, not what you once clicked. *Add the overlay* is checked while the general overlay is open: OBS opens it when it shows a scene with the overlay.
- **Saving in a step restarts the services**, so the change applies at once. Better not in the middle of a stream.
- A value that a `.local.toml` file sets is changed there, since that file wins. A value set by an environment variable has to be changed there by you.

That the setup was finished or dismissed is remembered in `data/setup.json`; delete the file to see the setup on the next start again.

## Internet setup

An optional page of its own (**http://127.0.0.1:8091/setup/internet**), linked from the last step of the guided setup and from the settings. It leads through putting the player page at a public address, so viewers can open it from anywhere. What happens there, and the same by hand: [Player page on the internet](internet.md).

| Step | What it does |
|------|--------------|
| **Set up the tunnel** | Explains Cloudflare Tunnel (with a domain of your own) or Tailscale Funnel (without one), with the values to copy |
| **Enter the address** | Saves it as `public_url` with `login = "redirect"` in [`web.toml`](configuration.md#webtoml), and restarts the services |
| **Tell Twitch** | Shows the exact redirect URLs for your Twitch application |
| **Check it** | Opens the address and says whether it leads to this game, or what is wrong; whether the admin area is closed there; and whether somebody has logged in there since the services started. **Take it offline** removes the address again |

The page can't see whether other ports are published too. Only ever publish the player page's.

## The header

| Element | Meaning |
|---------|---------|
| **Dashboard**, **Settings**, **Setup** | Switch between the pages |
| Status | `running` (all services), `partly running`, `stopped`, `failed` (at least one service crashed), `stopping`, or `config error` (the configuration is invalid, nothing could be built) |
| **Start** | Start every service that isn't running. If *no* service is running, the configuration files are read again first, so this also applies saved settings |
| **Stop** | Stop all services, in reverse start order. Twitch rewards are disabled, as when quitting |
| **Restart** | Stop everything, read the configuration again, start everything |
| ● (right) | Green while the page is connected to the manager. The page reconnects on its own |

Below the header, banners appear when something needs you:

- **A service asks for something**, e.g. *Twitch login needed: confirm the code ABCD1234* with an **Open** link. Follow it; the banner disappears once the login is confirmed. See [Twitch → Log in](twitch.md#3-log-in-once).
- **The configuration is invalid**: the error message, the same one `tgame check` prints. Fix it on the *Settings* page (the banner links there) or in the files, then press **Start**.
- **Settings were saved**: they apply after **Restart now**.

## Services and scenario

The left column of the dashboard lists every service with its state and a **Start**/**Stop** button. A failed service shows its error below its name; the full traceback is in the *Log* tab. Starting or stopping a single service keeps the configuration it was started with.

| Service | What it is |
|---------|------------|
| `game` | Runs the features, decides the active scenario |
| `overlay` | The overlay web page for OBS |
| `obs` | Connection to OBS (only if enabled in `obs.toml`) |
| `twitch` | Connection to Twitch (only if enabled) |

Stopping `game` means no action runs; stopping `twitch` disables the rewards. Handy for a break without quitting.

Services that connect to something outside (`obs`, `twitch`) show their connection below their name: green *connected*, or yellow *disconnected* with the reason and the time of the next attempt. They reconnect on their own, waiting a bit longer after each failed attempt; a disconnected service stays *running*. Only problems that a retry can't fix (a wrong OBS password, a revoked Twitch login) make a service *failed*.

*Not set up yet* lists features that can't be used before you set them up, each with a button that opens its setup. It disappears when all are ready.

*Scenario* shows the active scenario and the actions it offers right now.

### Stages and overlays

*Stages* shows what is on each [stage](overlay.md#stages) and since when, and what waits for its turn, in order. **Cancel** ends what is running now, and the next one begins; a channel point redemption for it is refunded if the viewer hadn't got it yet. If the show ended by itself a moment before your click, nothing happens: the next one isn't hit.

*Overlays* lists the general overlay and those of the features, with a link to each, and tells whether it is open somewhere (in OBS or a browser). It is there once a feature has an overlay of its own.

### Other pages

*Open page* has buttons for the other web UIs: the **[overlay](overlay.md)** (for the OBS Browser Source) and, when enabled, the **[player page](player-page.md)**. They open in a new tab. **Open Admin area** opens the player page's [admin area](player-page.md#opened-from-the-manager), signed in without Twitch. That works only in a browser on the computer the game runs on.

## Events

Every message on the bus, newest first (except `LiveCueUpdated` and `OverlayUpdated`, of which there can be several per second): events (something happened, e.g. `ActionTriggered`, `SceneChanged`) and commands (something should happen, e.g. `PlayCue`, `SendChatMessage`). Click an entry to see all its data. The [message catalogue](../dev/architecture.md#message-catalogue) explains each one.

- **Filter** matches the message name and its content, e.g. a viewer name.
- **Pause** stops the list from moving while you read; entries are kept and shown when you unpause.
- The page keeps the last 1000 entries. A newly opened page gets the last `history_size` messages and log lines from the manager.

## Log

The same log lines as in the terminal (from `INFO` up), filtered by level, with their fields (`service=twitch redemption=...`) in grey. Warnings are yellow, errors red. Debug lines are only in the terminal (with `tgame -v`) and in the [log file](cli.md#logs).

## Settings

The *Settings* page (**http://127.0.0.1:8091/settings**) lists the sections on the left, one per configuration file: `app`, `scenarios`, `overlay`, `web` (*Player page*), `obs`, `twitch`, one per installed feature (`features/<key>`), and `manager`. The form is generated from the settings models in the code, so new features and new settings show up here without changes to the manager. The help texts below the keys come from the code as well.

The form shows the **effective** values: defaults, the config file, the local file and environment variables combined, as the system would use them.

The open section is part of the address (`/settings#obs`), so a reload or a bookmark opens it again.

**Save** and **Revert** stay greyed out until you change something in the form; changing a value back to what it was greys them out again. *Revert* throws your changes away and loads the section again. If you switch to another section, go to the dashboard, reload or close the tab with unsaved changes, you are asked first.

### What *Save* does

1. Only the values you **changed** are written. Defaults you didn't touch stay out of the file.
2. They are written to **`config/<section>.toml`** (e.g. `config/obs.toml`, `config/features/cards.toml`). Comments and formatting of everything else in the file are kept.
3. Before anything is written, the new values are checked, first the page itself (with the error shown next to the field) and then the whole system, e.g. that the `fallback` scenario still exists. If either fails, the file stays unchanged.
4. Changes **apply after a restart** of the system (banner **Restart now**, or **Restart** in the header). Changes to the `manager` page apply when `tgame` itself is restarted.

### What the UI doesn't write

- **Values from a local file or environment variable** are shown greyed out with *Set in obs.local.toml* (or the variable name). They would win over `config/<section>.toml` anyway, so change them where they are set.
- **Secrets** (the OBS password) are never shown, and the settings page never writes them. The [guided setup](#guided-setup) saves the OBS password for you; or put it in the `.local.toml` file by hand; see [Configuration](configuration.md#files). That also keeps them out of git.

### Things to know

- **Long lists** (more than five entries) get a toolbar: a **filter** that matches any value inside an entry (a name, an id, `pistol`…), the number of entries, and **Expand all** / **Collapse all**. Each entry is collapsed under its name, which follows your typing, and has ↑ ↓ (move), **Duplicate** (a copy right below) and **Remove**.
- **Lists are saved as a whole.** Changing one entry rewrites the list in the file, and comments *inside* that list are lost. Values equal to the default are left out of rewritten list items, except the fields that tell kinds apart (a trigger's `kind`).
- **Features can save their own settings** the same way, e.g. the cards feature when a collection is created or enabled on its [Card catalog page](player-page.md#admin-area). Those saves show up like yours: the *restart to apply* banner and a log line.
- **Clearing an optional value** (unticking *set*) removes the key from the file, so the default applies again. TOML has no "empty" value.
- **Removing an entry that comes from the defaults** (e.g. a rarity in the cards feature's `new_collection`) has no effect: tables are merged with the defaults key by key, so it comes back. Lists don't have this problem.
- If a file was **edited by hand** while the page was open, *Save* refuses and asks you to reload the page (*Revert*), so nothing is overwritten by accident. To see the file's new values without any changes of yours, click the section in the list again.
- Overlay templates and images are not settings; they are read live, see [Overlay](overlay.md).

### Export and import

Settings can be saved to a file and loaded again, one page at a time or all pages at once, e.g. to move a setup to another computer. The same works from the command line: [`tgame config`](cli.md#tgame-config).

**Export** (on a page, top right; for every page under **All pages: export / import** at the bottom of the list) downloads a TOML file (`obs.toml`, `features-cards.toml`, `tgame-settings.toml`). Choose what goes into it:

| Choice | Contents |
|--------|----------|
| **Only my changes** | What `config/<section>.toml` sets: your values that differ from the defaults |
| **All values (with defaults)** | Every effective value. Importing such a file writes the defaults into your file too, so later default changes in an update don't reach those values |

**Secrets** and values from a **`.local.toml` file or environment variable** are never exported: they belong to one computer. The file starts with a `tgame_export` line that names the page and the versions of tgame and of the page's feature; the import reads it, it never ends up in a config file.

**Import…** on a page: choose the file and a mode, then **Load into form**.

| Mode | Result |
|------|--------|
| **Add** | Your values stay; only what you don't have yet comes from the file (new list entries with an `id`, values you haven't set) |
| **Override** | Like *Add*, but where both set something, the file wins |
| **Replace** | The file becomes the page's config file; everything it doesn't set goes back to the defaults |

- **List entries with an `id`** are matched by it: *Add* keeps your entry and adds those with new ids, *Override* replaces an entry with the same id as a whole and adds the new ones. Other lists (e.g. a scenario's `scenes`) count as one value.
- **Nothing is saved yet.** The result is in the form as unsaved changes: look at them, then **Save** (or **Revert**). Saving checks them like any edit. After a *Replace*, *Save* writes a new file: its comments are lost, a secret that was in it is kept.
- Values the file sets for **secrets**, or for keys a local file or variable sets, are skipped with a warning.
- **Refused**: a file exported from another page, a file of all pages (use *All pages*), invalid TOML, unknown keys or invalid values (listed with their paths). **Warnings** above the form: the file was exported with another release of tgame or another version of the feature (check the result: settings may have changed), or it has no `tgame_export` line (written by hand), so this couldn't be checked.

**All pages: export / import** imports a file of all pages with the same modes. **Show changes** lists, per page, the keys the import would change, plus warnings (e.g. a page of a feature that isn't installed here is skipped). **Save N pages** then saves them together: the whole system is checked once with all of them, and if that fails, no page is written. Pages not in the file are not touched, also with *Replace*.

## Security

The manager can stop the system and write config files, so by default it only listens on `127.0.0.1` (this computer). It also refuses requests that other web pages in your browser might send to it. If you set `host = "0.0.0.0"` in `manager.toml` to open it from another computer, anyone on your network can operate it: only do that on a network you trust.

## Settings of the manager itself

`config/manager.toml`, read once when `tgame` starts; see [Configuration](configuration.md#managertoml).
