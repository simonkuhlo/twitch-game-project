// The cards feature's Boss fight page in the admin area: what the boss fight does now, and buttons
// to open, start, pause and cancel it. It asks the server again every second.

import { html, useState, useEffect, useRef, api, ActionButton, DataTable, StatusPill, loadStyles } from "/static/player.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin/boss_fight";
const REFRESH_MS = 1000;

const PHASES = {
  none: ["", "No boss fight"],
  sign_up: ["running", "Sign-up is open"],
  waiting: ["running", "Waiting for the last duel replays"],
  fight: ["running", "The fight is running"],
  over: ["", "Over"],
};

const COLUMNS = [
  { key: "name", title: "Fighter", cell: (f) => f.name },
  { key: "character", title: "Character", cell: (f) => f.character },
  { key: "health", title: "Health", numeric: true, cell: (f) => health(f.health, f.max_health) },
];

const health = (now, most) =>
  now === null ? "" : now > 0 ? `${Math.ceil(now)} / ${Math.ceil(most)}` : "dead";

const clock = (seconds) => {
  const whole = Math.ceil(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
};

// The status, kept up to date, and a function that sends a command.
function useBossFight() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const newest = useRef(0); // an answer that was overtaken by a later request doesn't count
  const ask = async (method, path) => {
    const request = ++newest.current;
    const answer = await api(method, path);
    if (request !== newest.current) return;
    setStatus(answer);
    setError("");
  };
  useEffect(() => {
    let timer;
    let left = false;
    const refresh = async () => {
      try {
        await ask("GET", API);
      } catch (e) {
        setError(e.message);
      }
      if (!left) timer = setTimeout(refresh, REFRESH_MS);
    };
    refresh();
    return () => { left = true; clearTimeout(timer); };
  }, []);
  const send = async (command) => {
    try {
      await ask("POST", `${API}/${command}`);
    } catch (e) {
      setError(e.message);
    }
  };
  return { status, error, send };
}

export function AdminPage() {
  const { status, error, send } = useBossFight();
  if (!status) return error ? html`<section class="card"><p class="error">${error}</p></section>` : html`<p class="muted">Loading...</p>`;
  const { phase, paused, fighters } = status;
  const goesOn = ["sign_up", "waiting", "fight"].includes(phase);
  const [tone, text] = PHASES[phase];
  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">Boss fight${status.boss && `: ${status.boss}`}</h2>
        <${StatusPill} tone=${paused ? "" : tone}>${paused ? `${text} (paused)` : text}<//>
      </div>
      ${!status.boss && html`
        <p>No boss is set, so there can't be a boss fight. Choose a character card as <code>boss</code>
          in <code>[settings.boss_fight]</code> of the cards settings (in the manager), then restart the system.</p>`}
      ${status.boss && phase === "none" && html`
        <p class="muted">Opening the sign-up shows the reward to join. There are no duels until the fight is over.</p>`}
      ${phase === "over" && html`<p class="muted">The next one can be opened in a moment.</p>`}
      ${status.seconds_left !== null && html`
        <p>${phase === "sign_up" ? "Starts in" : "Time left"} <b class="time-left">${clock(status.seconds_left)}</b></p>`}
      ${status.boss_health !== null && html`<p>Boss: <b>${health(status.boss_health, status.boss_max_health)}</b></p>`}
      <div class="row">
        ${phase === "none" && html`<${ActionButton} disabled=${!status.boss} action=${() => send("open")}>Open sign-up<//>`}
        ${phase === "sign_up" && html`
          <${ActionButton} disabled=${fighters.length === 0} title=${fighters.length === 0 ? "Nobody has joined yet" : undefined}
            action=${() => send("start")}>Start now<//>`}
        ${goesOn && html`
          <${ActionButton} class="ghost" action=${() => send(paused ? "resume" : "pause")}>${paused ? "Continue" : "Pause"}<//>
          <${ActionButton} class="danger" confirm="Cancel this boss fight? Everybody gets their points back and keeps their cards."
            action=${() => send("cancel")}>Cancel fight<//>`}
      </div>
      ${error && html`<p class="error" role="alert">${error}</p>`}
    </section>
    ${phase !== "none" && html`
      <section class="card">
        <h2>Fighters <span class="muted small">${fighters.length} of ${status.places}</span></h2>
        <${DataTable} columns=${COLUMNS} rows=${fighters} empty="Nobody has joined yet." />
      </section>`}`;
}
