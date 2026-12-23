# Player page on the internet

By default only this computer can open the [player page](player-page.md). This guide puts it at an address of your own, e.g. `https://game.example.com`, so viewers can use it from anywhere and log in with one click. Replace `game.example.com` with your address everywhere below.

The game stays on your PC. A **Cloudflare Tunnel** connects it: a small program, `cloudflared`, opens an *outgoing* connection to Cloudflare, and Cloudflare sends visitors of your address through it. You open no ports in your router, viewers don't see your home IP address, and Cloudflare takes care of HTTPS. Cloudflare can read the traffic, because HTTPS ends there.

Only the player page goes online. The [manager](manager.md) and the [overlay](overlay.md) are on other ports, which the tunnel doesn't know. The page works while the game and `cloudflared` are running.

## 1. Move your domain to Cloudflare (once)

1. Create a Cloudflare account and add your domain with the **Free** plan.
2. Compare the DNS records Cloudflare found with those at your current provider, **especially the ones for mail (MX, TXT)**. A record missing here stops working in the next step.
3. At the company where you registered the domain, replace the nameservers with the two Cloudflare shows you. Wait until Cloudflare lists the domain as active; this can take hours.

The registration stays where it is; only the DNS moves.

## 2. Create the tunnel (once)

1. In the [Cloudflare dashboard](https://dash.cloudflare.com/?to=/:account/tunnels), open **Networking → Tunnels** and create a tunnel, e.g. `stream-game`.
2. Choose Windows, install `cloudflared` as shown, and run the command from the page in a terminal **opened as administrator**. It installs a Windows service that starts with the computer. The command contains the tunnel's token: treat it like a password.
3. When the tunnel is connected, open its **Routes** tab: **Add route → Published application**.
   - **Hostname**: your subdomain (`game`) and domain
   - **Service URL**: `http://localhost:8092`

Cloudflare creates the DNS record for the subdomain by itself. Publish **only** port 8092: 8090 (overlay) and 8091 (manager) have no login.

## 3. Register the addresses with Twitch (once)

In the [Twitch developer console](https://dev.twitch.tv/console/apps), open your application and add both to the **OAuth Redirect URLs**, character for character:

- `https://game.example.com/login/callback`
- `http://localhost:8092/login/callback` (for you, on this computer)

## 4. Configure the game

Create `config/web.local.toml` (git-ignored) and restart the game:

```toml
public_url = "https://game.example.com"
login = "redirect"
```

Leave `host` at `"127.0.0.1"`: the tunnel runs on the same computer. Links in chat (`!inventory`) now lead to the new address.

## 5. Check it

Open the address on a phone with Wi-Fi off and log in with Twitch. `https://game.example.com/admin` must say *Only admins can use this page*, also for you: the [admin area](player-page.md#admin-area) stays at `http://localhost:8092/admin`. To use it from elsewhere, set [`admin_from_internet`](configuration.md#webtoml); then everyone who gets into an admin's Twitch account gets into the admin area too.

## Taking it offline

- **For now**: stop the game, or stop the tunnel with `sc.exe stop cloudflared` in a terminal opened as administrator. It starts again with the computer.
- **For good**: delete the route in the dashboard and remove `public_url`.

`cloudflared` doesn't update itself on Windows; install a new version now and then.

## Troubleshooting

| Problem | Cause and fix |
|---------|---------------|
| Cloudflare shows error 502 | The tunnel runs, but the game doesn't, or the service URL has the wrong port |
| Cloudflare shows error 1016 or 1033 | `cloudflared` isn't running or isn't connected; look at the tunnel in the dashboard |
| *Invalid host header* (400) | `public_url` isn't the address you opened, or the game wasn't restarted. If the route has an **HTTP Host Header** (additional application settings), clear it |
| Twitch shows *redirect_mismatch* | The address isn't registered (step 3), or differs by a character |
| *Twitch didn't accept the login* | The game's log has Twitch's reason. *missing client secret*: the application's client type isn't **Public** ([Twitch](twitch.md#1-register-a-twitch-application-once)) |
| The configuration is refused because of `dev_login` | Dev login lets anyone log in as anyone, so it can't be combined with an HTTPS `public_url`; turn it off |
