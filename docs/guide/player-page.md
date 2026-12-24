# Player page

A web page where viewers log in with their Twitch account and use what the game's features offer them. With the [cards feature](../../features/cards/README.md): pick a character, equip cards into its slots, and browse their collection.

The game host serves it while the system runs: **http://localhost:8092/**. Settings are in [`config/web.toml`](configuration.md#webtoml).

By default only this computer can open it. It can also be opened to your home network ([Security](#security)) or [to the internet](internet.md).

## What viewers see

1. **Log in** with Twitch (see below). The page only learns who they are: their Twitch id, login name and display name. It gets no permissions on their account and keeps no Twitch token.
2. The **start page** lists the pages of the enabled features, e.g. *Your cards*.
3. A feature's page, e.g. the cards page:
   - **Character**: the characters the viewer can play, with their stats and slots: the default character, and every character whose card they own. *Play as …* makes one the active character. Shown once they have more than one.
   - **Loadout**: the active character's slot groups, each shown as its slots (a card of size 2 covers two). Cards are equipped by **drag and drop**:
     - from the collection onto a slot: an empty slot adds the card at the end of the group; a card adds it before that card, or replaces it if the group is full (the replaced card goes back to the collection);
     - onto another card of the same group: moves it to that position (the order matters in combat);
     - onto a slot of another group: moves it there, or swaps the two cards if that group is full;
     - back onto the collection: takes it out.

     While dragging, groups that can take the card are highlighted, and the slot under the pointer turns red if the drop isn't allowed. With a mouse, press and move; on a touch screen, hold a card for a moment, then drag; Escape cancels. The buttons still work too: *Remove* takes a card out, the collection's *Equip to…* adds one at the end of a group. *Save* stores the loadout; *Undo* discards changes. The page only offers moves the rules allow, and the server checks them again when saving.
   - **Collection**: every card the viewer owns, rarest first, each as a detailed card (name and slot size, image, kind and rarity, details such as weapon stats) with its copies and how many are still free below it. Loadout slots show the cards small (image and name). Character cards are in it too; they can't be equipped, the active one is marked *Active*.
   - **Duels**: wins, losses, draws and win rate, and their latest duels (result, opponent, characters, length, time).

A viewer's data is the same everywhere: cards pulled on stream appear on the page (after a reload), and `!loadout` in chat shows the loadout saved here.

## Admin area

**http://localhost:8092/admin**: find a player and see or change everything the game keeps about them. The page header shows an *Admin* link to admins only; everyone else gets *Only admins can use this page*, and the server refuses the admin API to them (`403`).

**Who is an admin:**

- **The broadcaster**: the Twitch account the [Twitch gateway](twitch.md) signed in with. The gateway announces it after signing in; the page remembers it in `data/web.sqlite3`, so it stays an admin while Twitch is off. Log in to the player page with that same Twitch account.
- **Logins in `admins`** in [`config/web.toml`](configuration.md#webtoml), e.g. `admins = ["my_mod"]` for moderators.
- **Dev logins** only when listed by their id, e.g. `admins = ["dev-Tester"]`. A dev login can pick any name, so the name alone never makes it an admin.

**Finding your way:** the menu on the left leads to the *Players*, to pages of the features and to their *Tools*. Every page has an address of its own, so reload, Back and bookmarks work. Leaving a page with unsaved changes asks first. (Older links, `/admin?player=<id>` and `/admin?tool=...`, still lead to the right page.)

**Players** lists everyone the game knows. Search by login or display name, and click a column's heading to sort (again to turn the order around). With the cards feature, the list shows how many cards each player owns and the duels they won and lost. Click a name to open the player.

**One player** has a page with tabs. With the [cards feature](../../features/cards/README.md#admin-panel):

- **Overview**: the active character, how many cards they own, their duel results.
- **Collection**: the cards the player owns, with search, filters by kind and rarity, and sorting; *All cards* instead of *Owned* shows the rest of the catalog too. **−** and **+** take or give one copy; or type a number and press Enter (0 takes the card away). *Give card* gives one copy of any card, *Open pack for them* opens a pack, silently (no overlay, no chat), and shows what was pulled. Taking copies away also unequips them. Character cards are included: giving one lets the player play that character. **Take all cards** removes every card and loadout and resets the character. Duels stay.
- **Characters**: the characters the player can play, each with its loadout as slots: every group shows how many are used and how many there are (*2 / 3*), a card is as wide as the slots it takes, and free slots are marked *empty*. *Make active* switches to a character, *×* removes an equipped card. If they chose a character whose card they no longer have, the page says so; they play the default one until they get the card again.
- **Duels**, the latest 50 (`duels.admin_history`): *Delete* forgets one duel, *Delete all duels* all of the player's. Their opponents' stats change too; cards burned in those duels stay used up.

Changes apply at once and are logged with the admin's login (manager log, `data/logs/tgame.jsonl`).

**Pages and tools:** features can add pages that aren't about one player (`/admin/f/<feature>/<key>`). The cards feature has a page and two tools:

- **Card catalog**: create, import, export, enable and remove collections, and edit their cards, packs (with the channel point reward that opens each), rarities and credits, each on a page of its own. A card is shown as players see it while you edit it, and what traits and passives do is put together from dropdowns. The game ships without cards, so this is where a new installation starts. *Save* writes to the collection's folder in `data/cards/collections/`; the game uses it after a **system restart** in the manager. Creating, enabling and removing a collection needs `tgame run` or `tgame dev` (the manager). See the [cards README](../../features/cards/README.md#card-catalog-editor).
- **Balancing**: build loadouts (or copy a player's), simulate many duels between every pair, read the win rates. See the [cards README](../../features/cards/README.md#balancing).
- **Simulators**: play a pack opening (tab *Pack opening*: rolled from a pack, or with picked cards) or one real duel replay (tab *Duel replay*) on the overlay, to try out overlay styling. A test duel can have several fighters per side, set up by hand, at random or from players' loadouts. For duels, a form changes the replay settings (speed, times, texts) for this one replay, or saves them; what the replay looks like is designed in the [combat lab](../../features/cards/README.md#combat-lab). Changes no player data and posts nothing in chat. See the [cards README](../../features/cards/README.md#simulators).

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

With `dev_login = true` (put it into `config/web.local.toml`), the login box also offers a name field: any name logs in without Twitch. The viewer gets the id `dev-<name>`, the same one the [dev console](cli.md) uses, so `open_pack Alice` in the console and logging in as `Alice` here show the same cards.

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
- **Admin routes** are checked by the server on every request, for every feature: only the broadcaster and the logins in `admins` reach them. Anyone who can reach the page *and* log in as one of them can change any player's data, so keep the list short.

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
| *Only admins can use this page* as the broadcaster | The Twitch gateway hasn't signed in yet since this was added: start it once (or add your login to `admins`) |
