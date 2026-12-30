// The dashboard (/): services, scenario, the live event log and the log lines.

import { html, useState, ActionButton, StatusPill } from "/static/common/kit.js";
import { useStore } from "./store.js";
import { useShell } from "./shell.js";
import { openAdmin } from "./admin-link.js";

/** @typedef {import("./types.js").ServiceInfo} ServiceInfo */
/** @typedef {import("./types.js").ConnectionInfo} ConnectionInfo */
/** @typedef {import("./types.js").StageInfo} StageInfo */
/** @typedef {import("./types.js").OverlayInfo} OverlayInfo */

const LEVELS = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };

function clock(time) {
  const date = typeof time === "number" ? new Date(time * 1000) : new Date(time);
  return date.toLocaleTimeString([], { hour12: false });
}

export function Dashboard() {
  const [tab, setTab] = useState("events");
  return html`
    <main>
      <aside>
        <${FeatureSetups} />
        <section>
          <h2>Services</h2>
          <${Services} />
        </section>
        <section>
          <h2>Scenario</h2>
          <${Scenario} />
        </section>
        <${Stages} />
        <${Overlays} />
        <section>
          <h2>Open page</h2>
          <${WebUis} />
        </section>
      </aside>
      <section class="panel">
        <nav class="tabs">
          <button class=${tab === "events" ? "active" : ""} onClick=${() => setTab("events")}>Events</button>
          <button class=${tab === "log" ? "active" : ""} onClick=${() => setTab("log")}>Log</button>
        </nav>
        <${Events} hidden=${tab !== "events"} />
        <${Log} hidden=${tab !== "log"} />
      </section>
    </main>`;
}

/** What features still need from the streamer; nothing once they are ready. */
function FeatureSetups() {
  const { state } = useStore();
  const { flash } = useShell();
  const missing = state?.feature_setups.filter((f) => !f.ready) ?? [];
  if (!missing.length) return null;
  return html`
    <section id="feature-setups">
      <h2>Not set up yet</h2>
      <div class="web-links">
        ${missing.map((f) => html`
          <${ActionButton} key=${f.feature} class="primary" onError=${(e) => flash(e.message)}
            action=${() => openAdmin(f.feature)}>${f.title}<//>`)}
      </div>
    </section>`;
}

// --- services and scenario -------------------------------------------------------------

function Services() {
  const { state } = useStore();
  const { act } = useShell();
  if (!state) return null;
  if (!state.services.length) return html`<p class="muted">No services: the system isn't built.</p>`;
  return html`
    <table id="services"><tbody>
      ${state.services.map((/** @type {ServiceInfo} */ service) => {
        const active = service.state === "running" || service.state === "stopping";
        const url = `/api/services/${encodeURIComponent(service.name)}/${active ? "stop" : "start"}`;
        return html`
          <tr key=${service.name} data-service=${service.name}>
            <td>
              <strong>${service.name}</strong>
              ${service.error && html`<div class="error">${service.error}</div>`}
              ${service.connections.map((c) => html`<${Connection} connection=${c} />`)}
            </td>
            <td><${StatusPill} tone=${service.state}>${service.state}<//></td>
            <td><${ActionButton} class="small" disabled=${service.state === "stopping"}
              action=${() => act("POST", url)}>${active ? "Stop" : "Start"}<//></td>
          </tr>`;
      })}
    </tbody></table>`;
}

function Connection({ connection: c }) {
  const parts = [`${c.target}: ${c.state}`];
  if (c.detail) parts.push(`(${c.detail})`);
  if (c.retry_in_seconds != null) {
    parts.push(`next attempt ${clock(Date.parse(c.created_at) / 1000 + c.retry_in_seconds)}`);
  }
  return html`<div class=${`connection ${c.state}`}>${parts.join(" ")}</div>`;
}

function Scenario() {
  const { state } = useStore();
  if (!state) return html`<div class="muted">unknown</div>`;
  if (!state.scenario) {
    const running = state.services.some((x) => x.state === "running");
    return html`<div class="muted">${running ? "unknown" : "system not running"}</div>`;
  }
  const { name, actions } = state.scenario;
  return html`
    <div id="scenario">
      <strong>${name ?? "none"}</strong>
      <div class="chips">
        ${actions.length
          ? actions.map((a) => html`<span class="chip">${a}</span>`)
          : html`<span class="muted">no actions available</span>`}
      </div>
    </div>`;
}

/** Who has the stages; nothing while the game isn't running. */
function Stages() {
  const { state } = useStore();
  const { act } = useShell();
  if (!state?.stages.length) return null;
  return html`
    <section id="stages">
      <h2>Stages</h2>
      ${state.stages.map((/** @type {StageInfo} */ { stage, running, waiting }) => html`
        <div class="stage" key=${stage} data-stage=${stage}>
          <strong>${stage}</strong>
          ${running
            ? html`<div class="show">
                <span>${running.title} <span class="muted">since ${clock(running.since)}</span></span>
                <${ActionButton} key=${running.show} class="small" title="Ends it now. What waits comes next."
                  action=${() => act("POST", `/api/stages/${encodeURIComponent(stage)}/cancel`, { show: running.show })}>Cancel<//>
              </div>`
            : html`<div class="muted">free</div>`}
          ${waiting.length > 0 && html`<ol class="waiting">
            ${waiting.map((show) => html`<li key=${show.show}>${show.title}</li>`)}
          </ol>`}
        </div>`)}
    </section>`;
}

/** Which overlays are open. Only once features have some of their own: before, the setup says it. */
function Overlays() {
  const { state } = useStore();
  if (!state || state.overlays.length < 2) return null;
  return html`
    <section id="overlays">
      <h2>Overlays</h2>
      ${state.overlays.map((/** @type {OverlayInfo} */ overlay) => html`
        <div class="overlay" key=${overlay.key ?? ""}>
          <a href=${overlay.url} target="_blank" rel="noopener">${overlay.title}</a>
          <span class=${overlay.pages ? "" : "warn"}>${overlay.pages ? `open${overlay.pages > 1 ? ` (${overlay.pages})` : ""}` : "not open"}</span>
        </div>`)}
    </section>`;
}

function WebUis() {
  const { state } = useStore();
  const { flash } = useShell();
  if (!state) return null;
  if (!state.web_uis.length) return html`<p class="muted">No web pages.</p>`;
  return html`
    <div class="web-links">
      ${state.web_uis.map((ui) => html`
        <a key=${ui.name} class="open-link" href=${ui.url} target="_blank" rel="noopener">
          Open ${ui.name}
        </a>`)}
      ${state.web_uis.some((ui) => ui.name === "Player page") && html`
        <${ActionButton} class="open-link" onError=${(e) => flash(e.message)} action=${() => openAdmin()}
          title="Signs you in without Twitch, on this computer only">Open Admin area<//>`}
    </div>`;
}

// --- events and log ----------------------------------------------------------------------

function Events({ hidden }) {
  const { events, clear } = useStore();
  const [filter, setFilter] = useState("");
  const [frozen, setFrozen] = useState(null); // the list as it was when paused
  const needle = filter.trim().toLowerCase();
  const shown = (frozen ?? events).filter((e) =>
    !needle || `${e.name} ${JSON.stringify(e.data)}`.toLowerCase().includes(needle));
  return html`
    <div class="tab" hidden=${hidden}>
      <div class="toolbar">
        <input type="search" placeholder="Filter by name or content" value=${filter}
          onInput=${(e) => setFilter(e.target.value)} />
        <label><input type="checkbox" checked=${frozen !== null}
          onChange=${(e) => setFrozen(e.target.checked ? events : null)} /> Pause</label>
        <button onClick=${() => { clear("events"); if (frozen) setFrozen([]); }}>Clear</button>
      </div>
      <ol id="events" class="entries">
        ${shown.map((e) => html`<${EventEntry} key=${e.id} entry=${e} />`)}
      </ol>
    </div>`;
}

function EventEntry({ entry }) {
  const text = JSON.stringify(entry.data);
  return html`
    <li>
      <details>
        <summary>
          <span class="time">${clock(entry.time)}</span>
          <span class=${`kind ${entry.kind}`}>${entry.kind}</span>
          <strong>${entry.name}</strong>
          <span class="summary">${text === "{}" ? "" : text}</span>
        </summary>
        <pre>${JSON.stringify(entry.data, null, 2)}</pre>
      </details>
    </li>`;
}

function Log({ hidden }) {
  const { log, clear } = useStore();
  const [level, setLevel] = useState(20);
  const shown = log.filter((e) => (LEVELS[e.level] ?? 20) >= level);
  return html`
    <div class="tab" hidden=${hidden}>
      <div class="toolbar">
        <select value=${level} onChange=${(e) => setLevel(Number(e.target.value))}>
          <option value="10">Debug and above</option>
          <option value="20">Info and above</option>
          <option value="30">Warnings and errors</option>
          <option value="40">Errors only</option>
        </select>
        <button onClick=${() => clear("log")}>Clear</button>
      </div>
      <ol id="log" class="entries">
        ${shown.map((e) => html`
          <li key=${e.id} class=${e.level}>
            <span class="time">${clock(e.time)}</span>${e.level.padEnd(8)}<span class="logger">${e.logger}: </span>${e.text}
            ${Object.entries(e.fields ?? {}).map(([key, value]) => html`<span class="log-field"> ${key}=${value}</span>`)}
          </li>`)}
      </ol>
    </div>`;
}
