// The cards feature's Balancing page in the admin area: build loadouts, simulate every pair
// many times, read the win rates. Loadouts are kept in this browser (localStorage).

import { html, useState, useEffect, api, ActionButton, loadStyles } from "/static/player.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin";
const STORE = "tgame.cards.balancing";

const load = () => {
  try { return JSON.parse(localStorage.getItem(STORE)) || null; } catch { return null; }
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
  const saved = load();
  const first = catalog.characters[0].id;
  const [contenders, setContenders] = useState(saved?.contenders || [
    { name: "Loadout 1", character: first, cards: [] },
    { name: "Loadout 2", character: first, cards: [] },
  ]);
  const [runs, setRuns] = useState(saved?.runs || catalog.default_runs);
  const [seed, setSeed] = useState("");
  const [result, setResult] = useState(null);
  const [problems, setProblems] = useState([]);
  useEffect(() => localStorage.setItem(STORE, JSON.stringify({ contenders, runs })), [contenders, runs]);

  const n = contenders.length;
  const duels = (n * (n - 1)) / 2 * (Number(runs) || 0);
  const names = contenders.map((c) => c.name.trim());
  const unique = new Set(names).size === n && names.every(Boolean);
  const update = (i, change) => setContenders(contenders.map((c, j) => (j === i ? { ...c, ...change } : c)));
  const remove = (i) => setContenders(contenders.filter((_, j) => j !== i));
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
        catalog and combat rules (sides alternate). Cards go into slots like auto-equip does.</p>
      <div class="balance-grid">
        ${contenders.map((c, i) => html`
          <${ContenderEditor} key=${i} contender=${c} catalog=${catalog}
            onChange=${(change) => update(i, change)}
            onCopy=${() => add({ ...c, name: freshName(c.name), cards: [...c.cards] })}
            onRemove=${n > 2 ? () => remove(i) : null} />`)}
      </div>
      <div class="row">
        <button class="ghost" onClick=${() => add({ name: freshName("Loadout"), character: first, cards: [] })}>Add loadout</button>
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

function ContenderEditor({ contender, catalog, onChange, onCopy, onRemove }) {
  const cards = Object.fromEntries(catalog.cards.map((c) => [c.id, c]));
  const character = catalog.characters.find((c) => c.id === contender.character) || catalog.characters[0];
  const room = character.slots.reduce((sum, s) => sum + s.amount, 0);
  const used = contender.cards.reduce((sum, id) => sum + (cards[id]?.size || 1), 0);
  return html`
    <div class="contender">
      <div class="row">
        <input value=${contender.name} onInput=${(e) => onChange({ name: e.target.value })} />
        <select value=${character.id} onChange=${(e) => onChange({ character: e.target.value })}>
          ${catalog.characters.map((c) => html`<option value=${c.id}>${c.name}</option>`)}
        </select>
      </div>
      <div class="chips">
        ${contender.cards.length === 0 && html`<span class="muted">No cards</span>`}
        ${contender.cards.map((id, i) => html`
          <span class="chip" style=${{ borderColor: cards[id]?.color || "#888" }}>
            ${cards[id]?.name || id}
            <button class="small ghost" onClick=${() => onChange({ cards: contender.cards.filter((_, j) => j !== i) })}>×</button>
          </span>`)}
      </div>
      <div class="row">
        <select value="" onChange=${(e) => { const id = e.target.value; e.target.value = ""; if (id) onChange({ cards: [...contender.cards, id] }); }}>
          <option value="">Add card…</option>
          ${catalog.cards.map((c) => html`<option value=${c.id}>${c.name} (${c.rarity} ${c.kind_name})</option>`)}
        </select>
        <span class=${used > room ? "error small" : "muted small"}>${used}/${room} slots</span>
        <span class="grow"></span>
        <button class="small ghost" onClick=${onCopy}>Copy</button>
        ${onRemove && html`<button class="small ghost" onClick=${onRemove}>Remove</button>`}
      </div>
    </div>`;
}

// Adds a player's active character with its current loadout.
function PlayerImport({ onImport }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState([]);
  useEffect(() => {
    if (!query.trim()) { setFound([]); return undefined; }
    const timer = setTimeout(() => {
      api("GET", `/api/admin/players?q=${encodeURIComponent(query.trim())}&limit=8`).then(setFound).catch(() => setFound([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  const pick = async (player) => {
    const data = await api("GET", `${API}/players/${encodeURIComponent(player.id)}`);
    const character = data.characters.find((c) => c.id === data.active_character);
    onImport({ name: player.display_name, character: character.id, cards: Object.values(character.loadout).flat() });
    setQuery("");
  };
  return html`
    <span class="player-import">
      <input type="search" placeholder="Add a player's loadout…" value=${query} onInput=${(e) => setQuery(e.target.value)} />
      ${found.length > 0 && html`
        <span class="found">
          ${found.map((p) => html`<${ActionButton} class="small ghost" action=${() => pick(p)}>${p.display_name}<//>`)}
        </span>`}
    </span>`;
}

function Results({ result }) {
  const pct = (m) => `${Math.round(m.win_rate * 100)}%`;
  const tone = (m) => (m.win_rate >= 0.6 ? "strong" : m.win_rate <= 0.4 ? "weak" : "even");
  const detail = (m) => `${m.wins} won · ${m.losses} lost · ${m.draws} drawn · ⌀ ${m.average_duration.toFixed(1)}s`;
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
                : html`<td class="num muted">–</td>`)}
              <td class=${`num ${tone(result.overall[i])}`} title=${detail(result.overall[i])}><b>${pct(result.overall[i])}</b></td>
            </tr>`)}
        </tbody>
      </table>
    </section>`;
}
