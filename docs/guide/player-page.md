# Player page

A web page where viewers log in with their Twitch account and use what the game's features offer them. With the [cards feature](../../features/cards/README.md): pick a character, equip cards into its slots, and browse their collection.

The game host serves it while the system runs: **http://localhost:8092/**. Settings are in [`config/web.toml`](configuration.md#webtoml).

For now the page is meant for **this computer and your home network** only (decision #49 in the [game plan](../game-plan.md)). Making it reachable for viewers on the internet (HTTPS, hosting or a tunnel) is a later step.

## What viewers see

1. **Log in** with Twitch (see below). The page only learns who they are: their Twitch id, login name and display name. It gets no permissions on their account and keeps no Twitch token.
2. The **start page** lists the pages of the enabled features, e.g. *Your cards*.
3. A feature's page, e.g. the cards page:
   - **Character**: the configured characters with their stats and slots; *Play as …* makes one the active character.
   - **Loadout**: the active character's slot groups and the cards in them. *Remove* takes a card out; the collection's *Equip to…* puts one in. *Save* stores the loadout; *Undo* discards changes. The page only offers moves the rules allow, and the server checks them again when saving.
   - **Collection**: every card the viewer owns, rarest first, with how many copies are still free.

A viewer's data is the same everywhere: cards pulled on stream appear on the page (after a reload), and `!loadout` in chat shows the loadout saved here.

## Logging in

Logins need the **client ID** of your Twitch application in [`config/twitch.toml`](configuration.md#twitchtoml), the same one the Twitch gateway uses ([Twitch → Register a Twitch application](twitch.md#1-register-a-twitch-application-once)). Without it, the page says Twitch logins aren't set up.

`login` in `web.toml` picks one of two ways:

### `device_code` (default)

The page shows a code, e.g. `ABCD-EFGH`, and a link to [twitch.tv/activate](https://www.twitch.tv/activate). The viewer opens it on any device, logs in to Twitch, and confirms the code; the page notices within a few seconds and logs them in.

Nothing else to set up. It works however the page is reached (`localhost`, a LAN address), because Twitch never has to send the browser back to it. It's the same flow the streamer uses for the gateway's own login.

### `redirect`

A classic *Log in with Twitch* button: the browser goes to Twitch and comes back logged in.

Setup: in the [Twitch developer console](https://dev.twitch.tv/console/apps), open your application and add `redirect_url` from `web.toml` (default `http://localhost:8092/login/callback`) to the **OAuth Redirect URLs**, character for character.

Twitch only sends browsers back to `http://localhost` or HTTPS addresses, so this works on **this computer only**. If the page is opened as `127.0.0.1`, it first switches to `localhost` (a login cookie is tied to one address).

### Dev login (testing)

With `dev_login = true` (put it into `config/web.local.toml`), the login box also offers a name field: any name logs in without Twitch. The viewer gets the id `dev-<name>`, the same one the [dev console](cli.md) uses, so `open_pack Alice` in the console and logging in as `Alice` here show the same cards.

### Sessions

A login lasts `session_days` (default 30) and survives restarts: sessions are stored in `data/web.sqlite3`. *Log out* ends it. Deleting `data/web.sqlite3` logs everyone out.

## Security

The page changes player data, so it has the same protections as the [manager UI](manager.md#security):

- **Bound to this computer** by default (`host = "127.0.0.1"`). `host = "0.0.0.0"` opens it to your network; the log then warns that it is reachable from other devices. The page is plain HTTP: anyone in the same network could read the traffic, including the login cookie.
- **Changes need a custom header** (`X-Tgame`), which other websites open in the same browser can't send, so they can't change a viewer's loadout behind their back.
- **Host names are checked** while bound to `127.0.0.1` (against DNS rebinding).
- The **login cookie** is `HttpOnly` (scripts can't read it) and `SameSite=Strict`.
- Twitch tokens are checked to belong to **your** application, then revoked right away.
- **Dev login** lets anyone log in as anyone. Leave it off unless you are testing alone.

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| *Twitch logins aren't set up yet* | No `client_id` in `config/twitch.toml` / `twitch.local.toml` |
| Redirect login: Twitch shows *redirect_mismatch* | `redirect_url` isn't registered in the Twitch app, or differs (port, `localhost` vs `127.0.0.1`, trailing `/`) |
| *Invalid host header* (400) | The page is bound to `127.0.0.1` but opened through another name. Use `localhost`, or set `host` |
| The page isn't reachable from a phone | `host` is `127.0.0.1`; set `"0.0.0.0"` and open `http://<this computer's LAN IP>:8092/`. A firewall may also block the port |
| Port 8092 is taken | Change `port` (and `redirect_url`, if you use the redirect login) |
| New cards don't show | Reload the page; it loads the data once |
