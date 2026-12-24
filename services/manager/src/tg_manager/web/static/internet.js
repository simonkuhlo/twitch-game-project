// The internet setup (/setup/internet): puts the player page at a public address, through a
// Cloudflare Tunnel or Tailscale Funnel. Optional, and like the guided setup it remembers
// nothing: the address is a setting, and whether it works is checked when the page opens.
// Only the chosen way is kept in this browser, because changing a domain can take hours.

import { html, useState, useEffect, useCallback, api, ActionButton } from "/static/common/kit.js";
import { useStore } from "./store.js";
import { Copy, Status, Wizard, useProblem } from "/static/common/wizard.js";

/** @typedef {import("./types.js").StateSnapshot} StateSnapshot */
/** @typedef {import("./types.js").SetupDetails} SetupDetails */
/** @typedef {import("./types.js").InternetCheck} InternetCheck */

const CLOUDFLARE = "https://dash.cloudflare.com/";
const CLOUDFLARE_TUNNELS = "https://dash.cloudflare.com/?to=/:account/tunnels";
const TAILSCALE = "https://tailscale.com/download/windows";
const TWITCH_APPS = "https://dev.twitch.tv/console/apps";
const WAY = "tgame-internet-way";

/** @typedef {"cloudflare" | "tailscale"} Way */
/** Everything a step gets. `check` is null while nothing was checked.
 * @typedef {{ state: StateSnapshot, details: SetupDetails, reload: () => Promise<void>, way: Way,
 *   setWay: (way: Way) => void, check: InternetCheck | null, checking: boolean, problem: string,
 *   runCheck: () => Promise<void> }} StepProps */

const reached = ({ check }) => check?.outcome === "reached";

const STEPS = [
  { key: "tunnel", title: "Set up the tunnel", component: TunnelStep, done: reached },
  { key: "address", title: "Enter the address", component: AddressStep, done: ({ details }) => details.internet.address !== null },
  { key: "twitch", title: "Tell Twitch", component: TwitchStep, done: ({ state }) => state.internet_login !== null },
  { key: "check", title: "Check it", component: CheckStep,
    done: (props) => reached(props) && !props.check.admin_open && props.state.internet_login !== null },
];

/** What a failed check means and what to do, by outcome. */
const EXPLAINED = {
  unknown_address: {
    cloudflare: "This address doesn't exist yet. Did you add the route to the tunnel, with exactly this name? A new address can take a few minutes, and a domain you just moved up to a day.",
    tailscale: "This address doesn't exist yet. Is it spelled like Tailscale shows it? A new address can take up to 10 minutes.",
  },
  no_https: {
    cloudflare: "The address has no valid certificate. A new one can take some minutes. Cloudflare's free certificate covers game.example.com, but not a.game.example.com.",
    tailscale: "The address has no valid certificate yet. The first one can take some minutes.",
  },
  unreachable: {
    cloudflare: "Nothing answers at this address. Check your internet connection and the address.",
    tailscale: "Nothing answers at this address. Is Tailscale running and connected, and did you run the command?",
  },
  no_tunnel: "Cloudflare knows the address, but the tunnel isn't connected. Is cloudflared installed and running? The tunnel's page at Cloudflare shows its state.",
  game_not_found: "The tunnel works, but doesn't find the game. Compare the port in the tunnel with the one in the first step.",
  wrong_port: "The tunnel leads to the wrong place on this computer, probably to the manager or the overlay. Change it to the player page's port now: the others have no login. If the port is right, clear the route's HTTP Host Header.",
  other_game: "Another copy of the game answers at this address. Is it also running on another computer, or twice on this one?",
  other_site: "Something else answers at this address, not the game. Is the name already used by a website, or does Cloudflare show visitors a login or a check first?",
};

function explain(/** @type {InternetCheck} */ check, /** @type {Way} */ way) {
  const text = EXPLAINED[check.outcome];
  return typeof text === "string" ? text : text[way];
}

export function InternetSetup() {
  const { state } = useStore();
  const [details, setDetails] = useState(/** @type {SetupDetails | null} */ (null));
  const [failed, setFailed] = useState("");
  const [check, setCheck] = useState(/** @type {InternetCheck | null} */ (null));
  const [checking, setChecking] = useState(false);
  const [problem, setProblem] = useState("");
  const [chosen, setChosen] = useState(/** @type {Way | null} */ (localStorage.getItem(WAY)));

  const reload = useCallback(async () => {
    try {
      setDetails(await api("GET", "/api/setup"));
      setFailed("");
    } catch (error) {
      setFailed(error.message);
    }
  }, []);
  const configError = state?.system.config_error;
  useEffect(() => { reload(); }, [reload, configError]);

  const runCheck = useCallback(async () => {
    setProblem("");
    setChecking(true);
    try {
      setCheck(await api("POST", "/api/setup/internet/check"));
    } catch (error) {
      setCheck(null);
      setProblem(error.message);
    } finally {
      setChecking(false);
    }
  }, []);
  const address = details?.internet.address ?? null;
  useEffect(() => {
    setCheck(null);
    setProblem("");
    if (address !== null) runCheck();
  }, [address, runCheck]);

  if (failed) {
    return html`<main class="single"><section class="panel padded">
      <p>The setup can't start, because the settings can't be read:</p><pre>${failed}</pre>
      <p>Fix them in the <a href="/settings">settings</a>.</p></section></main>`;
  }
  if (!state || !details) return html`<main class="single"><section class="panel padded"><p class="muted">Loading…</p></section></main>`;

  const saved = address === null ? null : new URL(address).hostname.endsWith(".ts.net") ? "tailscale" : "cloudflare";
  const setWay = (/** @type {Way} */ way) => {
    localStorage.setItem(WAY, way);
    setChosen(way);
  };
  const way = chosen ?? saved ?? "cloudflare";
  /** @type {StepProps} */
  const props = { state, details, reload, way, setWay, check, checking, problem, runCheck };
  return html`<main class="single"><${Wizard} steps=${STEPS} props=${props} /></main>`;
}

// --- the tunnel -----------------------------------------------------------------------------

function TunnelStep(/** @type {StepProps} */ props) {
  const { way, setWay } = props;
  const option = (/** @type {Way} */ key, title, text) => html`
    <label class="check"><input type="radio" name="way" checked=${way === key} onChange=${() => setWay(key)} />
      <span><b>${title}</b><br /><span class="muted">${text}</span></span></label>`;
  return html`
    <p>So far only this computer can open the player page. A <b>tunnel</b> lets viewers open it from anywhere, while
      the game stays on your computer. You open no ports in your router, and viewers don't see your home's IP address.
      This is optional: the game works without it.</p>
    <div role="radiogroup" aria-label="Kind of address">
      ${option("cloudflare", "I have a domain, or want to buy one", "Cloudflare Tunnel, for an address like game.example.com. Free, except for the domain.")}
      ${option("tailscale", "I have no domain", "Tailscale Funnel, for a free address like my-pc.tail1234.ts.net. In beta, and with a limit on how much traffic it carries.")}
    </div>
    ${way === "cloudflare" ? html`<${Cloudflare} ...${props} />` : html`<${Tailscale} ...${props} />`}`;
}

function PortWarning({ port }) {
  return html`<${Status} tone="warn"><span>Only ever publish port <b>${port}</b>, the player page. The manager and the
    overlay have other ports and no login: anyone who reached them could control your game.</span><//>`;
}

function Cloudflare(/** @type {StepProps} */ { details }) {
  const { port } = details.internet;
  return html`
    <h4>1. Move your domain to Cloudflare</h4>
    <p class="muted">Skip this if Cloudflare already manages it. The registration stays where it is.</p>
    <ol>
      <li>Create a free account at <a href=${CLOUDFLARE} target="_blank" rel="noopener">Cloudflare</a> and add your
        domain with the <b>Free</b> plan.</li>
      <li>Cloudflare lists the DNS records it found. Compare them with those at your current provider.
        <${Status} tone="warn"><span><b>Do you get email at this domain?</b> Then make sure that all <b>MX</b> and${" "}
          <b>TXT</b> records are in the list before you go on. If one is missing, your email stops working with the
          next step.</span><//></li>
      <li>Where you registered the domain, replace the <b>nameservers</b> with the two Cloudflare shows. Wait until
        Cloudflare says the domain is active. That can take hours; you can close this page meanwhile.</li>
    </ol>
    <h4>2. Create the tunnel</h4>
    <ol>
      <li>Open <a href=${CLOUDFLARE_TUNNELS} target="_blank" rel="noopener">Networking → Tunnels</a> at Cloudflare and
        create a tunnel, for example <code>stream-game</code>.</li>
      <li>Choose <b>Windows</b>, install <code>cloudflared</code> as shown there, and run the command from that page in
        a terminal <b>opened as administrator</b>. The command contains a password for your tunnel, so never show it
        on stream.</li>
      <li>When the tunnel is connected, open <b>Routes → Add route → Published application</b>. Choose a${" "}
        <b>subdomain</b>, for example <code>game</code>, and your domain. As <b>Service URL</b> enter:
        <${Copy} text=${`http://localhost:${port}`} /></li>
    </ol>
    <${PortWarning} port=${port} />
    <p class="muted">Cloudflare can read the traffic, because the encryption ends there.</p>`;
}

function Tailscale(/** @type {StepProps} */ { details }) {
  const { port } = details.internet;
  return html`
    <ol>
      <li>Install <a href=${TAILSCALE} target="_blank" rel="noopener">Tailscale</a> on this computer and log in. The free
        plan is enough.</li>
      <li>Open a terminal and run this command:
        <${Copy} text=${`tailscale funnel --bg ${port}`} /></li>
      <li>The first time, it shows a link. Open it and allow <b>Funnel</b>.</li>
      <li>The command then shows your address. It starts with <code>https://</code> and ends with${" "}
        <code>.ts.net</code>. You need it in the next step.</li>
    </ol>
    <p class="muted">The address contains the name of this computer, and viewers see it. You can rename the computer in
      Tailscale's admin console before you go on.</p>
    <${PortWarning} port=${port} />
    <p class="muted">It keeps running after a restart of the computer, until you turn it off.</p>`;
}

// --- the address ----------------------------------------------------------------------------

function AddressStep(/** @type {StepProps} */ { details, reload, way }) {
  const { address, dev_login: devLogin } = details.internet;
  const [text, setText] = useState(address ?? "");
  const [problem, guarded] = useProblem();
  const unchanged = text.trim() === (address ?? "");
  return html`
    <p>Under which address do viewers find the player page? Links in chat will lead there.</p>
    ${address && html`<${Status} tone="ok"><span>The game uses <b>${address}</b>.</span><//>`}
    ${devLogin && html`<${Status} tone="warn"><span>The test login is on: anyone could log in as anyone. Turn off${" "}
      <b>Dev login</b> in the <a href="/settings#web">settings</a> first.</span><//>`}
    <label class="input">Address
      <input value=${text} spellcheck=${false} autocomplete="off"
        placeholder=${way === "cloudflare" ? "game.example.com" : "my-pc.tail1234.ts.net"}
        onInput=${(e) => setText(e.currentTarget.value)} />
    </label>
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <${ActionButton} class=${address ? "" : "primary"} disabled=${text.trim() === "" || unchanged} action=${guarded(async () => {
      await api("PUT", "/api/setup/internet", { address: text });
      await reload();
    })}>Use this address<//>
    <p class="muted">This also switches the player page to the login with one click, and restarts the game's services.</p>`;
}

// --- Twitch ---------------------------------------------------------------------------------

function TwitchStep(/** @type {StepProps} */ { state, details }) {
  const { address } = details.internet;
  const { client_id: clientId, redirect_urls: urls } = details.twitch;
  if (!clientId) {
    return html`<${Status} tone="warn"><span>Viewers log in through your Twitch application, and there is none yet.${" "}
      <a href="/setup">Connect Twitch</a> in the guided setup first.</span><//>`;
  }
  if (address === null) return html`<p>Enter the address first. Then the values to copy show up here.</p>`;
  return html`
    <p>Twitch sends viewers back to the player page after the login, but only to addresses you allow.</p>
    ${state.internet_login && html`<${Status} tone="ok">It works: ${state.internet_login} logged in at your address.<//>`}
    <ol>
      <li>Open the <a href=${TWITCH_APPS} target="_blank" rel="noopener">list of your applications</a> at Twitch and click${" "}
        <b>Manage</b> next to the one for the game.</li>
      <li>Under <b>OAuth Redirect URLs</b>, add each of these that isn't there yet, exactly as shown:
        ${urls.map((u) => html`<${Copy} key=${u} text=${u} />`)}</li>
      <li>Click <b>Save</b>.</li>
    </ol>
    <p class="muted">Twitch doesn't tell the game whether this is right. The next step finds out with a real login.</p>`;
}

// --- the check ------------------------------------------------------------------------------

function CheckStep(/** @type {StepProps} */ { state, details, reload, way, check, checking, problem, runCheck }) {
  const { address, admin_from_internet: adminAllowed } = details.internet;
  const [offlineProblem, guarded] = useProblem();
  if (address === null) return html`<p>The player page isn't on the internet yet. Enter the address first.</p>`;
  const works = check?.outcome === "reached";
  return html`
    <h4>1. The address leads to this game</h4>
    ${checking ? html`<${Status}>Opening ${address}…<//>`
      : problem ? html`<${Status} tone="bad">${problem}<//>`
      : works ? html`<${Status} tone="ok">${address} leads to this game.<//>`
      : check && html`<${Status} tone="bad">${explain(check, way)}${check.status ? ` (Status ${check.status})` : ""}<//>`}
    <${ActionButton} class=${works ? "" : "primary"} disabled=${checking} action=${runCheck}>Check again<//>

    <h4>2. The admin area is closed there</h4>
    ${!works ? html`<p class="muted">This is checked once the address works.</p>`
      : !check.admin_open ? html`<${Status} tone="ok">Closed. You reach it on this computer only.<//>`
      : adminAllowed ? html`<${Status} tone="warn"><span>Open for admins, because <b>Admin from internet</b> is on in the${" "}
          <a href="/settings#web">settings</a>. Whoever gets into an admin's Twitch account can change every player's
          data.</span><//>`
      : html`<${Status} tone="bad">Open for admins: the tunnel hides that visitors come from the internet. If you set an
          HTTP Host Header in the tunnel, clear it.<//>`}

    <h4>3. Viewers can log in</h4>
    ${state.internet_login
      ? html`<${Status} tone="ok">${state.internet_login} logged in there.<//>`
      : html`
        <p>Open <a href=${`${address}/`} target="_blank" rel="noopener">${address}</a> and log in with Twitch. This page
          notices when it worked. Best use your phone with Wi-Fi off, as your viewers would.</p>
        <${Status}>Nobody has logged in there since the game's services started.<//>
        <details><summary>The login doesn't work</summary>
          <ul>
            <li>Twitch shows <b>redirect_mismatch</b>: the address isn't in your Twitch application, or differs by a
              character. Go back one step.</li>
            <li>The page says <b>Twitch didn't accept the login</b>: the client type of your Twitch application must be${" "}
              <b>Public</b>.</li>
          </ul>
        </details>`}

    <h4>Take it offline</h4>
    <p class="muted">The game forgets the address, and links in chat lead to this computer again. Then stop the tunnel
      too: ${way === "cloudflare" ? html`delete the route at${" "}
        <a href=${CLOUDFLARE_TUNNELS} target="_blank" rel="noopener">Cloudflare</a>.` : "run this command in a terminal."}</p>
    ${way === "tailscale" && html`<${Copy} text="tailscale funnel --https=443 off" />`}
    ${offlineProblem && html`<${Status} tone="bad">${offlineProblem}<//>`}
    <${ActionButton} confirm="Take the player page off the internet? This restarts the game's services."
      action=${guarded(async () => {
        await api("DELETE", "/api/setup/internet");
        await reload();
      })}>Take it offline<//>`;
}
