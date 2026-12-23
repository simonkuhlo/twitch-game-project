# Player page on the internet

By default only this computer can open the [player page](player-page.md). This guide puts it at an address of your own, e.g. `https://game.example.com`, so viewers can use it from anywhere and log in with one click. Replace `game.example.com` with your address everywhere below.

**The easy way:** the manager's [internet setup](manager.md#internet-setup) (**http://127.0.0.1:8091/setup/internet**) leads through the following with the values to copy, saves the settings and checks the result. The rest of this page describes the same by hand.

The game stays on your PC. A **tunnel** connects it: a small program opens an *outgoing* connection to a service, which sends visitors of your address through it. You open no ports in your router, viewers don't see your home IP address, and HTTPS is included. There are two ways:

| | Cloudflare Tunnel | Tailscale Funnel |
|---|---|---|
| Address | On a domain of your own, `game.example.com` | Free, `my-pc.tail1234.ts.net` |
| You need | A domain managed by Cloudflare (steps 1 and 2) | A Tailscale account ([below](#without-a-domain-tailscale-funnel) instead of steps 1 and 2) |
| Limits | | In beta; limited bandwidth, Tailscale doesn't say how much |
| Who can read the traffic | Cloudflare, because HTTPS ends there | Nobody in between: HTTPS ends on your PC |

Only the player page goes online. The [manager](manager.md) and the [overlay](overlay.md) are on other ports, which the tunnel doesn't know. The page works while the game and the tunnel are running.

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

## Without a domain: Tailscale Funnel

Instead of steps 1 and 2:

1. Install [Tailscale](https://tailscale.com/download/windows) and log in. The free plan is enough.
2. The address will contain the name of your computer, visible to viewers. To change it, rename the computer in Tailscale's admin console first.
3. Run `tailscale funnel --bg 8092` in a terminal. The first time, it shows a link where you allow Funnel.
4. The command shows your address (`https://….ts.net`). It can take up to 10 minutes until it works everywhere.

It keeps running after a restart of the computer. Publish **only** port 8092. More: [Tailscale's documentation](https://tailscale.com/docs/features/tailscale-funnel).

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

- **For now**: stop the game. Or stop the tunnel: Tailscale with `tailscale funnel --https=443 off`, Cloudflare with `sc.exe stop cloudflared` in a terminal opened as administrator. It starts again with the computer.
- **For good**: **Take it offline** in the [internet setup](manager.md#internet-setup) (or remove `public_url`), and stop the Tailscale tunnel or delete the route in the Cloudflare dashboard.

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
