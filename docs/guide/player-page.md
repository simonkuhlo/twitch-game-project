# Player page

A web page where viewers log in with their Twitch account and use what the game's features offer them. With the [cards feature](../../features/cards/README.md): pick a character, equip cards into its slots, and browse their inventory.

The game host serves it while the system runs: **http://localhost:8092/**. Settings are in [`config/web.toml`](configuration.md#webtoml).

By default only this computer can open it. It can also be opened to your home network ([Security](#security)) or [to the internet](internet.md).

## What viewers see

1. **Log in** with Twitch (see below). The page only learns who they are: their Twitch id, login name and display name. It gets no permissions on their account and keeps no Twitch token.
2. The **start page** lists the pages of the enabled features, e.g. *Trading card game*.
3. A feature's page, e.g. the cards page. It has three tabs, each with its own address, so reload, Back and bookmarks work:
   - **Loadout**: the slots of one character, and next to them the cards for the selected row.
     - **Characters**: the default character, and every character whose card the viewer owns (shown once there is more than one). Choosing one opens its loadout; *Play as …* makes it the active character, the one that fights.
     - **Stats**: health, accuracy, crit chance and how often the character acts, and its passive if it has one.
     - **Rows**: each slot group is a row showing its slots; a card of size 2 covers two. Click a row to see the cards for it, with search, filters and sorting. The slots stay in place while the cards scroll. On a phone, the cards open over the page; *Done* or Back closes them.
     - **Equip** (or a click on the card) puts a card at the end of the row. Cards that can't go there right now are listed below with the reason, e.g. *Needs 2 slots, 1 free* or *Your only copy is in Passives*. *Move here* takes such a copy out of its other row, *Replace…* and *Swap with…* let it take the place of a card in the row.
     - Below an equipped card: **‹** and **›** change the order (a character uses the first weapon or other action card that is ready, from left to right), **i** shows the card's details, **×** takes it out.
     - **Drag and drop** does the same: from the cards onto any row, between slots, and back onto the cards to take a card out. An empty slot adds the card at the end of the row; a card moves aside, or is replaced or swapped if the row is full. Rows that can take the card are highlighted, and the slot under the pointer turns red if the drop isn't allowed. With a mouse, press and move; on a touch screen, hold a card for a moment, then drag; Escape cancels.
     - *Save* stores the loadout, *Undo* discards the changes; leaving with unsaved changes asks first. Until then, duels use the saved loadout. The server checks the rules again when saving.
   - **Inventory**: every card the viewer owns, rarest first, with the number of copies, and how many of all cards they have found. Search (name, type, description), filters by kind, rarity, weapon type and size, and sorting; they are part of the address. Cards still to find are shown as **?** with only their kind and rarity. Click a card for its details and which characters have it equipped.
   - **Duels**: wins, losses, draws and win rate, and their latest duels (result, opponent, characters, length, time).

A viewer's data is the same everywhere: cards pulled on stream appear on the page (after a reload), and `!loadout` in chat shows the loadout saved here.

## Themes

Viewers choose a look under **Theme** at the top of every page, also without logging in: *Default*, *Night* (dark) or *Winter*. It applies at once and also to the admin area. The browser remembers it (cookie `tgame_theme`, for a year); the game stores nothing about the player. *Streamer's choice* follows the streamer's theme and seasons again.

**The default** is `theme` in [`config/web.toml`](configuration.md#webtoml), also in the manager's settings; it applies after restarting the system. **Seasons** replace it on certain days of the year; the game comes with *Winter* from 1 December to 6 January:

```toml
theme = "night"

[[seasons]]
theme = "winter"
first_day = "12-01"
last_day = "01-06"
```

Pages that are open when a season starts change on their next load. For no seasons, remove the `[[seasons]]` entries.

**Your own theme** is a stylesheet in `assets/themes/`, e.g. `assets/themes/pumpkin.css`, that sets the [shared variables](overlay.md#theme); those it leaves out keep their standard value:

```css
:root {
  --tg-color-scheme: dark; /* light or dark scrollbars, menus and checkboxes */
  --tg-bg: #1d1410;
  --tg-panel: #2b1d15;
  --tg-text: #f3e3d0;
  --tg-accent: #ff9a3c;
  --tg-accent-text: #241202;
}
```

Then list it in `config/web.toml` and restart the system:

```toml
[themes.pumpkin]
title = "Pumpkin"
css = "pumpkin.css"
```

Edits to the file show on the next page load. A file named like a shipped one (`night.css`, `winter.css`) replaces it. The themes don't change the overlay, which has a [stylesheet of its own](overlay.md#theme).

## Admin area

**http://localhost:8092/admin**: find a player and see or change everything the game keeps about them. The page header shows an *Admin* link to admins only; everyone else gets *Only admins can use this page*, and the server refuses the admin API to them (`403`).

**Who is an admin:**

- **The broadcaster**: the Twitch account the [Twitch gateway](twitch.md) signed in with. The gateway announces it after signing in; the page remembers it in `data/web.sqlite3`, so it stays an admin while Twitch is off. Log in to the player page with that same Twitch account.
- **Logins in `admins`** in [`config/web.toml`](configuration.md#webtoml), e.g. `admins = ["my_mod"]` for moderators.
- **Dev logins** only when listed by their id, e.g. `admins = ["dev-Tester"]`. A dev login can pick any name, so the name alone never makes it an admin.

- **The streamer, from the manager**: see below.

### Opened from the manager

On the computer the game runs on, the [manager](manager.md) opens the admin area without a login: **Open Admin area** on the dashboard, or a feature's setup. This also works before Twitch is connected. The header then says *This computer* instead of a name. You aren't logged in as a player: the pages for viewers still ask you to log in, and if you are logged in, you stay so.

The manager makes a link that works **once**, within `operator_link_seconds` (60 seconds). After that the browser stays signed in for `operator_hours` (12 hours), or until *Log out*. Both are in [`web.toml`](configuration.md#webtoml). A bookmark of the admin area works for that long; then open it from the manager again.

### Finding your way

The menu on the left leads to the *Players*, to pages of the features and to their *Tools*. Every page has an address of its own, so reload, Back and bookmarks work. Leaving a page with unsaved changes asks first. (Older links, `/admin?player=<id>` and `/admin?tool=...`, still lead to the right page.)

**Players** lists everyone the game knows. Search by login or display name, and click a column's heading to sort (again to turn the order around). With the cards feature, the list shows how many cards each player owns and the duels they won and lost. Click a name to open the player.

**One player** has a page with tabs. With the [cards feature](../../features/cards/docs/admin-area.md#admin-area):

- **Overview**: the active character, how many cards they own, their duel results.
- **Inventory**: the cards the player owns, with search, filters by kind and rarity, and sorting; *All cards* instead of *Owned* shows the rest of the catalog too. **−** and **+** take or give one copy; or type a number and press Enter (0 takes the card away). *Give card* gives one copy of any card players can get, *Open pack for them* opens a pack, silently (no overlay, no chat), and shows what was pulled. Taking copies away also unequips them. Character cards are included: giving one lets the player play that character. Cards players can't use have a label (*Trophy*, *Unobtainable*); see [Restricted cards](../../features/cards/docs/collections.md#restricted-cards). **Take all cards** removes every card and loadout and resets the character. Duels stay.
- **Characters**: the characters the player can play, each with its loadout as slots: every group shows how many are used and how many there are (*2 / 3*), a card is as wide as the slots it takes, and free slots are marked *empty*. *Make active* switches to a character, *×* removes an equipped card. If they chose a character whose card they no longer have, the page says so; they play the default one until they get the card again.
- **Duels**, the latest 50 (`duels.admin_history`): *Delete* forgets one duel, *Delete all duels* all of the player's. Their opponents' stats change too; cards burned in those duels stay used up.
- **Boss fights**, the latest 50 (`boss_fight.admin_history`): the result, the boss, how many fought, when the player joined and whether they survived. *Delete* and *Delete all boss fights* only remove this player; the others keep the fight. Cards burned in it stay used up.

Changes apply at once and are logged with the admin's login (manager log, `data/logs/tgame.jsonl`).

**Setting features up:** while a feature needs something from you before viewers can use it, its guided setup is the first entry of the menu (`/admin/setup/<feature>`). The [manager](manager.md#guided-setup) lists the setups too. The cards feature has [one](../../features/cards/README.md#before-anyone-can-play). Setups can restart the system, so what they saved applies at once. Every admin can do this, also mods in `admins`; the game and the overlay stop for a few seconds, so better not in the middle of a stream.

**Pages and tools:** features can add pages that aren't about one player (`/admin/f/<feature>/<key>`). The cards feature has two pages and two tools:

- **Boss fight**: choose the boss and its cards, and if you like allies for the viewers, without a restart. Open the sign-up for the fight, start it early, pause it, or cancel it (everybody gets their points back and keeps their cards), and see who takes part and how it goes. See [Boss fight page](../../features/cards/docs/admin-area.md#boss-fight-page).
- **Card catalog**: create, import, export, enable and remove collections, and edit their cards, packs (with the channel point reward that opens each), rarities and credits, each on a page of its own. A card is shown as players see it while you edit it, and what cards do is put together from dropdowns. The game ships without cards, so this is where a new installation starts. *Save* writes to the collection's folder in `data/cards/collections/`; the game uses it after a **system restart** in the manager. Creating, enabling and removing a collection needs `tgame run` or `tgame dev` (the manager). See [Card catalog editor](../../features/cards/docs/admin-area.md#card-catalog-editor).
- **Balancing**: build loadouts slot by slot (or copy a player's), simulate many duels between every pair, read the win rates. See [Balancing](../../features/cards/docs/admin-area.md#balancing).
- **Simulators**: play a pack opening (tab *Pack opening*: rolled from a pack, or with picked cards) or one real duel replay (tab *Duel replay*) on the overlay, to try out overlay styling. A test duel can have several fighters per side, set up by hand, at random or from players' loadouts. Each fighter shows its slots; select a slot group to choose from the cards that fit it, whoever owns them. For duels, a form changes the replay settings (speed, times, texts) for this one replay, or saves them; what the replay looks like is designed in the [combat lab](../../features/cards/docs/cues.md#combat-lab). Changes no player data and posts nothing in chat. See [Simulators](../../features/cards/docs/admin-area.md#simulators).

## Logging in

Logins need the **client ID** of your Twitch application in [`config/twitch.toml`](configuration.md#twitchtoml), the same one the Twitch gateway uses ([Twitch → Register a Twitch application](twitch.md#1-register-a-twitch-application-once)). Without it, the page says Twitch logins aren't set up.

`login` in `web.toml` picks one of two ways:

### `device_code` (default)

The page shows a code, e.g. `ABCD-EFGH`, and a link to [twitch.tv/activate](https://www.twitch.tv/activate). The viewer opens it on any device, logs in to Twitch, and confirms the code; the page notices within a few seconds and logs them in.

Nothing else to set up. It works however the page is reached (`localhost`, a LAN address), because Twitch never has to send the browser back to it. It's the same flow the streamer uses for the gateway's own login.

### `redirect`

One click on *Log in with Twitch*: the browser goes to Twitch and comes back logged in, to the page it started from.

Setup: in the [Twitch developer console](https://dev.twitch.tv/console/apps), open your application and add these to the **OAuth Redirect URLs**, character for character:

- `http://localhost:8092/login/callback` (with your `port`)
- `<public_url>/login/callback`, if you have an HTTPS [`public_url`](internet.md)

Twitch only sends browsers back to `http://localhost` or HTTPS addresses, so this works on **this computer and at an HTTPS address**, not at a LAN address. If the page is opened as `127.0.0.1`, it first switches to `localhost` (a login cookie is tied to one address).

### Dev login (testing)

With `dev_login = true` (put it into `config/web.local.toml`), the login box also offers a name field: any name logs in without Twitch. The viewer gets the id `dev-<name>`, the same one the [dev console](cli.md) uses, so `open_pack Alice` in the console and logging in as `Alice` here show the same cards. Admins listed as `dev-<name>` get a button of their own, *Continue as &lt;name&gt;*. To try the pages without changing your game, use [`tgame sandbox`](cli.md#tgame-sandbox).

### Sessions

A login lasts `session_days` (default 30) and survives restarts: sessions are stored in `data/web.sqlite3`. *Log out* ends it. Deleting `data/web.sqlite3` logs everyone out.

## Security

The page changes player data, so it has the same protections as the [manager UI](manager.md#security):

- **Bound to this computer** by default (`host = "127.0.0.1"`). `host = "0.0.0.0"` opens it to your network; the log then warns that it is reachable from other devices. Set [`public_url`](configuration.md#webtoml) too, so links in chat lead there. The page is plain HTTP: anyone in the same network could read the traffic, including the login cookie.
- **On the internet** only through HTTPS, see [Player page on the internet](internet.md). At an HTTPS `public_url` the cookies are `Secure`, the admin area is closed unless `admin_from_internet` is on, and the game refuses to start with `dev_login`.
- **Changes need a custom header** (`X-Tgame`), which other websites open in the same browser can't send, so they can't change a viewer's loadout behind their back.
- **Host names are checked** while bound to `127.0.0.1` (against DNS rebinding): only `localhost` and the name in `public_url` are answered.
- **Only the login method set in `login`** is available; the other one answers `404`.
- The **login cookie** is `HttpOnly` (scripts can't read it) and `SameSite=Strict`.
- Twitch tokens are checked to belong to **your** application, then revoked right away.
- **Dev login** lets anyone log in as anyone. Leave it off unless you are testing alone.
- **Admin routes** are checked by the server on every request, for every feature: only the broadcaster, the logins in `admins` and the streamer [from the manager](#opened-from-the-manager) reach them. Anyone who can reach the page *and* log in as one of them can change any player's data, so keep the list short.
- **Links from the manager** only work on the computer the game runs on, never from your network, a phone or the internet, whatever `host` and `admin_from_internet` say. The same goes for the session they start: its cookie is useless elsewhere. A link works once; opened from another device it is refused and used up. The game keeps only the hash of the link and of the cookie, and the link doesn't appear in the event log. Whoever can use the manager can use the admin area, so if you open the [manager](manager.md#security) to your network, others can create such links, but not use them on their devices.

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| *Twitch logins aren't set up yet* | No `client_id` in `config/twitch.toml` / `twitch.local.toml` |
| *Twitch isn't answering right now* | Network trouble or an error on Twitch's side. While the page shows a code it keeps trying by itself and the code stays valid; otherwise log in again in a moment |
| Redirect login: Twitch shows *redirect_mismatch* | `<address>/login/callback` isn't registered in the Twitch app, or differs (port, `localhost` vs `127.0.0.1`, trailing `/`) |
| *Invalid host header* (400) | The page is bound to `127.0.0.1` but opened through another name. Use `localhost`, or set `host` or `public_url` |
| The page isn't reachable from a phone | `host` is `127.0.0.1`; set `"0.0.0.0"` and open `http://<this computer's LAN IP>:8092/`. A firewall may also block the port |
| The link in chat says `localhost` | The game can't know which address viewers use. Set `public_url` in `web.toml`, e.g. `"http://<this computer's LAN IP>:8092"` |
| Port 8092 is taken | Change `port` (and the address registered with Twitch, if you use the redirect login) |
| New cards don't show | Reload the page; it loads the data once |
| *This link was used already or is too old* | Links from the manager work once and for a minute. Click *Open Admin area* in the manager again |
| *Only admins can use this page* as the broadcaster | The Twitch gateway hasn't signed in yet since this was added: start it once (or add your login to `admins`) |
