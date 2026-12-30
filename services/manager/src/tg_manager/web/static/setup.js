// The guided setup (/setup): OBS, scenes, overlay, Twitch, the features and a test. What is done is never
// remembered here: each step reads it from the running system (useStore()), so a reload or a
// restart in the middle loses nothing. The open step is part of the address (/setup#twitch).

import {
  html, useState, useEffect, useCallback, api, ActionButton,
} from "/static/common/kit.js";
import { useStore } from "./store.js";
import { useShell } from "./shell.js";
import { openAdmin } from "./admin-link.js";
import { Copy, Status, Wizard, useProblem } from "/static/common/wizard.js";

/** @typedef {import("./types.js").StateSnapshot} StateSnapshot */
/** @typedef {import("./types.js").SetupDetails} SetupDetails */
/** @typedef {import("./types.js").ObsScenesInfo} ObsScenesInfo */

const TWITCH_CONSOLE = "https://dev.twitch.tv/console/apps/create";
const TWITCH_APPS = "https://dev.twitch.tv/console/apps";
const TWITCH_SECURITY = "https://www.twitch.tv/settings/security";
/** Like the server's check (TwitchSetupRequest), to say it before sending. */
const CLIENT_ID = /^[A-Za-z0-9]{5,64}$/;

const service = (/** @type {StateSnapshot} */ state, name) => state.services.find((s) => s.name === name);
const overlayOpen = (/** @type {StateSnapshot} */ state) => state.overlays.some((o) => o.key === null && o.pages > 0);
const connected = (state, name) =>
  service(state, name)?.connections.some((c) => c.state === "connected") ?? false;

/** Everything a step gets. `scenes` is null while OBS isn't connected.
 * @typedef {{ state: StateSnapshot, details: SetupDetails, scenes: ObsScenesInfo | null,
 *   reload: () => Promise<void> }} StepProps */

/** The steps in order; `done` and `shown` read the state of the running system. */
const STEPS = [
  { key: "obs", title: "Connect OBS", component: ObsStep, done: ({ state }) => connected(state, "obs") },
  { key: "scenes", title: "Choose scenes", component: ScenesStep, done: scenesChosen },
  { key: "overlay", title: "Add the overlay", component: OverlayStep, done: ({ state }) => overlayOpen(state) },
  { key: "twitch", title: "Connect Twitch", component: TwitchStep, done: ({ state }) => state.account !== null },
  { key: "features", title: "Set up the features", component: FeaturesStep, shown: ({ state }) => state.feature_setups.length > 0,
    done: ({ state }) => state.feature_setups.every((f) => f.ready) },
  { key: "finish", title: "Test and finish", component: FinishStep, done: ({ state }) => state.setup_finished },
];

const shownSteps = (/** @type {StepProps} */ props) => STEPS.filter((s) => s.shown?.(props) ?? true);

function scenesChosen(/** @type {StepProps} */ { details, scenes }) {
  if (details.fallback !== null) return true;
  return scenes !== null && Object.values(details.scenarios).flat().some((s) => scenes.scenes.includes(s));
}

export function Setup() {
  const { state } = useStore();
  const [details, setDetails] = useState(/** @type {SetupDetails | null} */ (null));
  const [scenes, setScenes] = useState(/** @type {ObsScenesInfo | null} */ (null));
  const [problem, setProblem] = useState("");

  const reload = useCallback(async () => {
    try {
      setDetails(await api("GET", "/api/setup"));
      setProblem("");
    } catch (error) {
      setProblem(error.message);
    }
  }, []);
  const configError = state?.system.config_error;
  useEffect(() => { reload(); }, [reload, configError]);

  const obsUp = state !== null && connected(state, "obs");
  useEffect(() => {
    if (!obsUp) {
      setScenes(null);
      return;
    }
    api("GET", "/api/setup/obs/scenes").then(setScenes, () => setScenes(null));
  }, [obsUp]);

  if (problem) {
    return html`<main class="single"><section class="panel padded">
      <p>The setup can't start, because the settings can't be read:</p><pre>${problem}</pre>
      <p>Fix them in the <a href="/settings">settings</a>.</p></section></main>`;
  }
  if (!state || !details) return html`<main class="single"><section class="panel padded"><p class="muted">Loading…</p></section></main>`;

  /** @type {StepProps} */
  const props = { state, details, scenes, reload };
  return html`<main class="single"><${Wizard} steps=${shownSteps(props)} props=${props}
    leave=${!state.setup_finished && html`<${LeaveButton} />`} /></main>`;
}

function LeaveButton({ label = "Don't show again", class: cls = "" }) {
  const { showState } = useStore();
  const { navigate, flash } = useShell();
  return html`<${ActionButton} class=${cls} onError=${(e) => flash(e.message)} action=${async () => {
    showState(await api("POST", "/api/setup/finish"));
    navigate("/");
  }}>${label}<//>`;
}

// --- OBS ------------------------------------------------------------------------------------

function ObsStep(/** @type {StepProps} */ { state, details, reload }) {
  const [host, setHost] = useState(details.obs.host);
  const [port, setPort] = useState(String(details.obs.port));
  const [password, setPassword] = useState("");
  const [problem, guarded] = useProblem();
  const up = connected(state, "obs");
  return html`
    <p>The game follows your OBS scenes, so viewers can only use it when you want them to.</p>
    ${up && html`<${Status} tone="ok">Connected to OBS.<//>`}
    <ol>
      <li>In OBS, open <b>Tools → WebSocket Server Settings</b>.</li>
      <li>Tick <b>Enable WebSocket server</b>, then click <b>Apply</b>.</li>
      <li>Click <b>Show Connect Info</b>, copy the <b>Server Password</b> and paste it here.</li>
    </ol>
    <label class="input">Server password
      <input type="password" autocomplete="off" value=${password}
        placeholder=${details.obs.has_password ? "Saved. Leave empty to keep it" : ""}
        onInput=${(e) => setPassword(e.currentTarget.value)} />
    </label>
    <details>
      <summary>OBS uses another port or runs on another computer</summary>
      <label class="input">Address <input value=${host} onInput=${(e) => setHost(e.currentTarget.value)} /></label>
      <label class="input">Port <input type="number" min="1" max="65535" value=${port}
        onInput=${(e) => setPort(e.currentTarget.value)} /></label>
    </details>
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <${ActionButton} class=${up ? "" : "primary"} action=${guarded(async () => {
      await api("PUT", "/api/setup/obs", { host: host.trim(), port: Number(port), password: password || null });
      setPassword("");
      await reload();
    })}>${up ? "Connect again" : "Connect"}<//>
    <p class="muted">Connecting tests the password, saves it on this computer only and restarts the game's services.</p>`;
}

function ScenesStep(/** @type {StepProps} */ { state, details, scenes, reload }) {
  const names = Object.keys(details.scenarios);
  const [scenario, setScenario] = useState(details.fallback ?? names[0] ?? "");
  const [chosen, setChosen] = useState(/** @type {string[] | null} */ (null));
  const [problem, guarded] = useProblem();
  if (names.length === 0) {
    return html`<p>There is no scenario to choose scenes for. Add one in the <a href="/settings#scenarios">settings</a>.</p>`;
  }
  const saved = details.scenarios[scenario] ?? [];
  const ticked = chosen ?? saved;
  const listed = scenes ? [...scenes.scenes, ...saved.filter((s) => !scenes.scenes.includes(s))] : [];
  const takenBy = (scene) => names.find((n) => n !== scenario && details.scenarios[n].includes(scene));
  const changed = ticked.length !== saved.length || ticked.some((s) => !saved.includes(s));
  const always = details.fallback === scenario;
  const active = state.scenario?.name;
  return html`
    <p>Viewers can use the game while one of these scenes is live.</p>
    <${Status} tone=${active ? "ok" : ""}>
      ${active ? html`The game is active right now (scenario <b>${active}</b>).` : "The game isn't active right now."}<//>
    ${names.length > 1 && html`
      <label class="input">Scenario
        <select value=${scenario} onChange=${(e) => { setScenario(e.currentTarget.value); setChosen(null); }}>
          ${names.map((n) => html`<option value=${n}>${n}</option>`)}
        </select>
      </label>`}
    ${scenes ? html`
      <div role="group" aria-label="Scenes">
        ${listed.map((scene) => html`
          <label class="check" key=${scene}>
            <input type="checkbox" checked=${ticked.includes(scene)} disabled=${Boolean(takenBy(scene))}
              onChange=${(e) => setChosen(e.currentTarget.checked ? [...ticked, scene] : ticked.filter((s) => s !== scene))} />
            ${scene}
            <span class="muted">${takenBy(scene) ? `used by scenario ${takenBy(scene)}`
              : !scenes.scenes.includes(scene) ? "not in OBS right now"
              : scene === scenes.current ? "live now" : ""}</span>
          </label>`)}
      </div>
      <${ActionButton} class="primary" disabled=${!changed} action=${guarded(async () => {
        await api("PUT", "/api/setup/scenes", { scenario, scenes: ticked });
        await reload();
        setChosen(null);
      })}>Save scenes<//>`
    : html`<p class="muted">Connect OBS to pick from your scenes.</p>`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <h4>Without choosing scenes</h4>
    <p class="muted">The game can also be active all the time, whatever OBS shows and even without OBS.</p>
    <${ActionButton} action=${guarded(async () => {
      await api("PUT", "/api/setup/fallback", { scenario: always ? null : scenario });
      await reload();
    })}>${always ? "Only in the chosen scenes" : "Always active"}<//>`;
}

function OverlayStep(/** @type {StepProps} */ { state, scenes }) {
  const [picked, setPicked] = useState("");
  const [key, setKey] = useState(/** @type {string | null} */ (null)); // null: the general overlay
  const [outcome, setOutcome] = useState("");
  const [problem, guarded] = useProblem();
  const scene = picked || scenes?.current || scenes?.scenes[0] || "";
  const overlay = state.overlays.find((o) => o.key === key) ?? state.overlays[0];
  const url = overlay?.url;
  const named = overlay?.key ? `“${overlay.title}”` : "The overlay";
  const messages = {
    added: `${named} was added to ${scene}.`,
    reused: `${named}, which you already had in another scene, now shows in ${scene} too.`,
    exists: `${scene} already has ${overlay?.key ? named : "the overlay"}. Nothing was changed.`,
  };
  return html`
    <p>The overlay is a transparent page that shows what happens in the game on your stream.</p>
    ${overlayOpen(state)
      ? html`<${Status} tone="ok">The overlay is open and connected to the game.<//>`
      : html`<${Status}>No overlay is open yet. OBS opens it once a scene with it is shown.<//>`}
    ${state.overlays.length > 1 && html`
      <p>Some features have overlays of their own, so you can place each of them where you like. Add every one you want to use.</p>
      <label class="input">Overlay
        <select value=${overlay?.key ?? ""} onChange=${(e) => { setKey(e.currentTarget.value || null); setOutcome(""); }}>
          ${state.overlays.map((o) => html`
            <option value=${o.key ?? ""}>${o.title}${o.pages ? " (open)" : ""}</option>`)}
        </select>
      </label>`}
    ${scenes ? html`
      <label class="input">Add it to this scene
        <select value=${scene} onChange=${(e) => { setPicked(e.currentTarget.value); setOutcome(""); }}>
          ${scenes.scenes.map((s) => html`<option value=${s}>${s}</option>`)}
        </select>
      </label>
      <${ActionButton} class="primary" action=${guarded(async () => {
        setOutcome("");
        setOutcome((await api("POST", "/api/setup/obs/overlay", { scene, overlay: overlay?.key ?? null })).outcome);
      })}>Add to OBS<//>
      <p class="muted">This adds one Browser Source to the scene, in the size of your stream. Nothing else in OBS
        changes. Repeat it for every scene that should show the overlay.</p>`
    : html`<p class="muted">Connect OBS to add it with one click.</p>`}
    ${outcome && html`<${Status} tone="ok">${messages[outcome]}<//>`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <details open=${!scenes}>
      <summary>Add it by hand</summary>
      <ol>
        <li>In OBS, choose the scene and click <b>+</b> under <b>Sources</b>, then <b>Browser</b>.</li>
        <li>Enter this <b>URL</b>: ${url ? html`<${Copy} text=${url} />` : "(start the system to see it)"}</li>
        <li>Set <b>Width</b> and <b>Height</b> to the size of your stream, e.g. 1920 and 1080.</li>
      </ol>
    </details>`;
}

// --- Twitch ---------------------------------------------------------------------------------

function TwitchStep(/** @type {StepProps} */ { state, details, reload }) {
  const { showState } = useStore();
  const twitch = details.twitch;
  const [clientId, setClientId] = useState("");
  const [problem, guarded] = useProblem();
  const running = service(state, "twitch");
  const prompt = state.prompts.find((p) => p.service === "twitch");
  const trouble = running?.connections.find((c) => c.state === "disconnected");
  const connect = (id) => guarded(async () => {
    await api("PUT", "/api/setup/twitch", { client_id: id });
    setClientId("");
    await reload();
  });

  const register = html`<${RegisterApp} urls=${twitch.redirect_urls} clientId=${clientId} setClientId=${setClientId}
    connect=${connect} primary=${!twitch.client_id} />`;

  return html`
    <p>With Twitch, viewers use the game through channel points and chat commands.</p>
    ${state.account && html`
      <${Status} tone="ok">
        <span class="grow">Signed in as <b>${state.account.name}</b>.</span>
        <${ActionButton} class="small" confirm="Sign out of this account and log in with another one?"
          action=${guarded(async () => showState(await api("POST", "/api/setup/twitch/change-account")))}>
          Use another account<//>
      <//>`}
    ${state.account?.channel_points === false && html`
      <${Status} tone="warn">Twitch offers channel points only to Affiliates and Partners, so viewers can't use
        rewards on this channel yet. Chat commands work.<//>`}
    ${prompt?.url && html`<${LoginPrompt} prompt=${prompt} />`}
    ${running?.state === "failed" && html`<${Status} tone="bad">${running.error}<//>`}
    ${running && !state.account && trouble && html`<${Status} tone="warn">Can't reach Twitch: ${trouble.detail}. Trying again.<//>`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    ${twitch.client_id && !state.account && !prompt && html`
      <${ActionButton} class="primary" action=${connect(null)}>
        ${running?.state === "failed" ? "Try again" : "Connect Twitch"}<//>`}
    ${twitch.client_id
      ? html`<details open=${running?.state === "failed"}><summary>Use another Twitch application</summary>${register}</details>`
      : register}`;
}

/** How to register the streamer's own Twitch application, and the field for its client ID. */
function RegisterApp({ urls, clientId, setClientId, connect, primary }) {
  const id = clientId.trim();
  const odd = id !== "" && !CLIENT_ID.test(id);
  return html`
    <div class="register">
      <p>The game talks to Twitch through a <b>Twitch application</b> that belongs to you. You register it once,
        and it's free. Think of it as a name tag: it tells Twitch which program is asking.</p>

      <h4>1. Get your account ready</h4>
      <p>Twitch only lets you register applications if your email address is verified and two-factor authentication
        is on. Both are in your <a href=${TWITCH_SECURITY} target="_blank" rel="noopener">Twitch security settings</a>.</p>

      <h4>2. Register the application</h4>
      <p><a class="button" href=${TWITCH_CONSOLE} target="_blank" rel="noopener">Open the registration form</a></p>
      <p>Log in if Twitch asks you to, then fill in the form like this:</p>
      <table class="form-guide">
        <tbody>
          <tr><th scope="row">Name</th><td>Any name nobody else uses, for example your channel's name followed by
            "stream game". You see it when you log in.</td></tr>
          <tr><th scope="row">OAuth Redirect URLs</th><td>
            ${urls.length > 1 ? "Add each of these, and click " : "Paste this, and click "}<b>Add</b>${urls.length > 1 ? " after each" : ""}:
            ${urls.map((u) => html`<${Copy} key=${u} text=${u} />`)}</td></tr>
          <tr><th scope="row">Category</th><td><b>Application Integration</b></td></tr>
          <tr><th scope="row">Client Type</th><td><b>Public</b>
            <div class="muted">Important: with <i>Confidential</i> the game can't stay logged in.</div></td></tr>
        </tbody>
      </table>
      <p>Tick <b>I'm not a robot</b> and click <b>Create</b>.</p>

      <h4>3. Copy the client ID</h4>
      <p>Your application is now in the <a href=${TWITCH_APPS} target="_blank" rel="noopener">list of your
        applications</a>. Click <b>Manage</b> next to it, copy the <b>Client ID</b> and paste it here. You don't need
        a client secret, so leave <b>New Secret</b> alone.</p>
      <label class="input">Client ID
        <input value=${clientId} spellcheck=${false} autocomplete="off" aria-invalid=${odd ? "true" : null}
          onInput=${(e) => setClientId(e.currentTarget.value)} />
      </label>
      ${odd && html`<p class="muted" role="status">That doesn't look like a client ID. It has only letters and digits,
        no spaces.</p>`}
      <${ActionButton} class=${primary ? "primary" : ""} disabled=${id === "" || odd} action=${connect(id)}>
        Use this application<//>
      <p class="muted">Next, Twitch shows a code to confirm the login. Connecting restarts the game's services.</p>
    </div>`;
}

function LoginPrompt({ prompt }) {
  // The address carries the code too (?device-code=...), so confirming it is one click.
  const code = new URL(prompt.url).searchParams.get("device-code");
  return html`
    <${Status} tone="warn">
      <div>
        <div>Log in <b>with your channel's account</b> and confirm this code:</div>
        ${code ? html`<div class="code">${code}</div>` : html`<div>${prompt.text}</div>`}
        <a href=${prompt.url} target="_blank" rel="noopener">Open Twitch</a>
        <span class="muted"> This page notices when you're done.</span>
      </div>
    <//>`;
}

// --- the features ---------------------------------------------------------------------------

function FeaturesStep(/** @type {StepProps} */ { state }) {
  const [problem, guarded] = useProblem();
  const player = state.web_uis.some((ui) => ui.name === "Player page");
  return html`
    <p>What the game offers comes from its features. These need something from you before viewers can use them:</p>
    <ul class="feature-setups">
      ${state.feature_setups.map((f) => html`
        <li key=${f.feature}>
          <${Status} tone=${f.ready ? "ok" : "warn"}>
            <span class="grow"><b>${f.title}</b>: ${f.ready ? "ready" : "not done yet"}</span>
            <${ActionButton} class=${f.ready ? "small" : "small primary"} disabled=${!player}
              action=${guarded(() => openAdmin(f.feature))}>${f.ready ? "Open again" : "Start"}<//>
          <//>
        </li>`)}
    </ul>
    ${!player && html`<${Status} tone="warn">This needs the player page, which is switched off in
      the <a href="/settings#web">settings</a>.<//>`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <p class="muted">Opens in a new tab, in the admin area of the player page. You are signed in there without Twitch,
      on this computer only. This page notices when you're done.</p>`;
}

// --- the end --------------------------------------------------------------------------------

function FinishStep(/** @type {StepProps} */ props) {
  const { state } = props;
  const [played, setPlayed] = useState(false);
  const [problem, guarded] = useProblem();
  return html`
    <p>Play a test and look at OBS: a message appears on the overlay for a few seconds.</p>
    ${!overlayOpen(state) && html`
      <${Status} tone="warn">No overlay is open, so there is nothing to see it on. In OBS, show a scene that has the overlay.<//>`}
    <${ActionButton} class="primary" disabled=${!overlayOpen(state)} action=${guarded(async () => {
      await api("POST", "/api/setup/test-cue");
      setPlayed(true);
    })}>Play a test<//>
    ${played && html`<${Status} tone="ok">The test is playing. Nothing there? Check that the overlay isn't hidden or
      covered by another source in OBS.<//>`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <h4>Your setup</h4>
    <ul class="summary">
      ${shownSteps(props).slice(0, -1).map((s) => html`<li key=${s.key}>${s.done(props) ? "✓" : "–"} ${s.title}${s.done(props) ? "" : html` <span class="muted">(not done)</span>`}</li>`)}
    </ul>
    <p class="muted">You can come back at any time: <b>Setup</b> at the top.
</p>
    <h4>Optional: let viewers open the player page from anywhere</h4>
    <p class="muted">So far only this computer can open it. To put it on the internet, with a domain of your own or
      a free address, follow <a href="/setup/internet">the internet setup</a>. The game works without it.</p>
    <${LeaveButton} class=${played ? "primary" : ""} label=${state.setup_finished ? "To the dashboard" : "Finish setup"} />`;
}
