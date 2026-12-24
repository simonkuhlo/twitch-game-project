// The cards feature's Balancing page in the admin area: build loadouts, simulate every pair
// many times, read the win rates. Loadouts are kept in this browser (localStorage).

import { html, useState, useEffect, api, ActionButton, loadStyles } from "/static/player.js";
import { ContenderEditor, PlayerImport, emptyFighter, restoreFighter, useOpenPicker } from "./contenders.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin";
const STORE = "tgame.cards.balancing";

const load = (catalog) => {
  try {
    const { contenders, runs } = JSON.parse(localStorage.getItem(STORE));
    return { contenders: contenders.map((c) => restoreFighter(catalog, c)), runs };
  } catch {
    return null;
  }
};

export function AdminPage() {
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("GET", `${API}/catalog`).then(setCatalog).catch((e) => setError(e.message)); }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!catalog) return html`<p class="muted">Loading…</p>`;
  return html`<${Balancing} catalog=${catalog} />`;
}

function Balancing({ catalog }) {
  const [saved] = useState(() => load(catalog));
  const empty = emptyFighter(catalog);
  const [contenders, setContenders] = useState(saved?.contenders || [
    { ...empty, name: "Loadout 1" },
    { ...empty, name: "Loadout 2" },
  ]);
  const [runs, setRuns] = useState(saved?.runs || catalog.default_runs);
  const [seed, setSeed] = useState("");
  const [result, setResult] = useState(null);
  const [problems, setProblems] = useState([]);
  useEffect(() => localStorage.setItem(STORE, JSON.stringify({ contenders, runs })), [contenders, runs]);

  const { pickerOf, close } = useOpenPicker();

  const n = contenders.length;
  const duels = (n * (n - 1)) / 2 * (Number(runs) || 0);
  const names = contenders.map((c) => c.name.trim());
  const unique = new Set(names).size === n && names.every(Boolean);
  const update = (i, change) => setContenders(contenders.map((c, j) => (j === i ? { ...c, ...change } : c)));
  const remove = (i) => { close(); setContenders(contenders.filter((_, j) => j !== i)); };
  const add = (c) => setContenders([...contenders, c]);
  const freshName = (base) => {
    let name = base, k = 2;
    while (names.includes(name)) name = `${base} ${k++}`;
    return name;
  };

  const run = async () => {
    setProblems([]);
    try {
      const body = { contenders: contenders.map((c) => ({ ...c, name: c.name.trim() })), runs: Number(runs) };
      if (seed !== "") body.seed = Number(seed);
      setResult(await api("POST", `${API}/balance`, body));
    } catch (e) {
      setProblems(Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d) : [e.message]);
    }
  };

  return html`
    <section class="card">
      <h2>Balancing</h2>
      <p class="muted">Every pair of loadouts fights the given number of duels with the current
        catalog and combat rules (sides alternate).</p>
      <div class="balance-grid">
        ${contenders.map((c, i) => html`
          <${ContenderEditor} key=${i} contender=${c} catalog=${catalog} ...${pickerOf(i)}
            onChange=${(change) => update(i, change)}
            onCopy=${() => add({ ...c, name: freshName(c.name) })}
            onRemove=${n > 2 ? () => remove(i) : null} />`)}
      </div>
      <div class="row">
        <button class="ghost" onClick=${() => add({ ...empty, name: freshName("Loadout") })}>Add loadout</button>
        <${PlayerImport} onImport=${(c) => add({ ...c, name: freshName(c.name) })} />
      </div>
      <div class="row">
        <label>Duels per pair <input class="count" type="number" min="1" value=${runs}
          onInput=${(e) => setRuns(e.target.value)} /></label>
        <label>Seed <input class="count" type="number" placeholder="random" value=${seed}
          onInput=${(e) => setSeed(e.target.value)} /></label>
        <span class=${duels > catalog.max_duels ? "error" : "muted"}>${duels} duels (at most ${catalog.max_duels})</span>
        <${ActionButton} action=${run} disabled=${!unique || duels < 1 || duels > catalog.max_duels}>Simulate<//>
      </div>
      ${!unique && html`<p class="error">Every loadout needs a unique name.</p>`}
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p}</li>`)}</ul>`}
    </section>
    ${result && html`<${Results} result=${result} />`}`;
}

function Results({ result }) {
  const pct = (m) => `${Math.round(m.win_rate * 100)}%`;
  const tone = (m) => (m.win_rate >= 0.6 ? "strong" : m.win_rate <= 0.4 ? "weak" : "even");
  const detail = (m) => `${m.wins} won · ${m.losses} lost · ${m.draws} drawn · Ø ${m.average_duration.toFixed(1)}s`;
  return html`
    <section class="card">
      <h2>Win rates</h2>
      <p class="muted">Row against column, ${result.runs} duels per pair, seeds ${result.seed}–${result.seed + result.runs - 1}.
        Hover a cell for details.</p>
      <table class="matrix">
        <thead>
          <tr><th></th>${result.names.map((n) => html`<th>${n}</th>`)}<th>Overall</th></tr>
        </thead>
        <tbody>
          ${result.names.map((name, i) => html`
            <tr>
              <th>${name}</th>
              ${result.matchups[i].map((m) => m
                ? html`<td class=${`num ${tone(m)}`} title=${detail(m)}>${pct(m)}${m.draws > 0 && html`<span class="muted small"> (${m.draws} d)</span>`}</td>`
                : html`<td class="num muted">—</td>`)}
              <td class=${`num ${tone(result.overall[i])}`} title=${detail(result.overall[i])}><b>${pct(result.overall[i])}</b></td>
            </tr>`)}
        </tbody>
      </table>
    </section>`;
}
