// The cards feature's Simulators page in the admin area: play pack-open and duel replays on
// the overlay without touching player data, to test styling and animations.

import { html, useState, useEffect, api, ActionButton, loadStyles } from "/static/player.js";
import { ContenderEditor, PlayerImport } from "./contenders.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin";

export function AdminPage() {
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("GET", `${API}/catalog`).then(setCatalog).catch((e) => setError(e.message)); }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!catalog) return html`<p class="muted">Loading...</p>`;
  return html`
    <${PackSimulator} catalog=${catalog} />
    <${DuelSimulator} catalog=${catalog} />`;
}

function PackSimulator({ catalog }) {
  const [viewer, setViewer] = useState("Preview");
  const [pack, setPack] = useState(catalog.packs[0]?.id || "");
  const [cards, setCards] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const byId = Object.fromEntries(catalog.all_cards.map((c) => [c.id, c]));
  // Characters are not in catalog.cards (equipable only), but the simulator may want them.
  // The /catalog endpoint only returns equipable cards; exact-card picks come from that list
  // plus we allow typing isn't needed. Good enough: use the equipable list and also show names.

  const play = async () => {
    setError("");
    try {
      const body = { pack, viewer: viewer.trim() || "Preview" };
      if (cards.length > 0) body.cards = cards;
      setResult(await api("POST", `${API}/simulate/pack`, body));
    } catch (e) {
      setError(Array.isArray(e.detail) ? e.detail.join(" ") : e.message);
    }
  };

  return html`
    <section class="card">
      <h2>Pack opening</h2>
      <p class="muted">Plays the pack-open overlay cue. Nothing is saved and no cards are given to anyone.</p>
      <div class="row">
        <label>Viewer name <input value=${viewer} onInput=${(e) => setViewer(e.target.value)} /></label>
        <label>Pack
          <select value=${pack} onChange=${(e) => setPack(e.target.value)}>
            ${catalog.packs.map((p) => html`<option value=${p.id}>${p.name}</option>`)}
          </select>
        </label>
      </div>
      <div class="row">
        <select value="" onChange=${(e) => { const id = e.target.value; e.target.value = ""; if (id) setCards([...cards, id]); }}>
          <option value="">Add exact card...</option>
          ${catalog.all_cards.map((c) => html`<option value=${c.id}>${c.name} (${c.rarity} ${c.kind_name})</option>`)}
        </select>
        ${cards.length > 0 && html`<button class="ghost" onClick=${() => setCards([])}>Clear (roll instead)</button>`}
      </div>
      ${cards.length > 0 && html`
        <div class="chips">
          ${cards.map((id, i) => html`
            <span class="chip" style=${{ borderColor: byId[id]?.color || "#888" }}>
              ${byId[id]?.name || id}
              <button class="small ghost" onClick=${() => setCards(cards.filter((_, j) => j !== i))}>x</button>
            </span>`)}
        </div>
        <p class="muted small">These exact cards will be shown. Clear the list to roll from the pack's real odds.</p>`}
      ${cards.length === 0 && html`<p class="muted small">No exact cards selected: the pack will be rolled using its real odds.</p>`}
      <div class="row">
        <${ActionButton} action=${play} disabled=${!pack || !viewer.trim()}>Play on overlay<//>
      </div>
      ${error && html`<p class="error">${error}</p>`}
      ${result && html`<p class="notice">Played <b>${result.pack}</b> for ${result.viewer}: ${result.cards.join(", ") || "(no cards)"}</p>`}
    </section>`;
}

function DuelSimulator({ catalog }) {
  const first = catalog.characters[0].id;
  const [contenders, setContenders] = useState([
    { name: "Fighter 1", character: first, cards: [] },
    { name: "Fighter 2", character: first, cards: [] },
  ]);
  const [seed, setSeed] = useState("");
  const [result, setResult] = useState(null);
  const [problems, setProblems] = useState([]);

  const names = contenders.map((c) => c.name.trim());
  const unique = new Set(names).size === contenders.length && names.every(Boolean);
  const update = (i, change) => setContenders(contenders.map((c, j) => (j === i ? { ...c, ...change } : c)));

  const play = async () => {
    setProblems([]);
    try {
      const body = { contenders: contenders.map((c) => ({ ...c, name: c.name.trim() })) };
      if (seed !== "") body.seed = Number(seed);
      setResult(await api("POST", `${API}/simulate/duel`, body));
    } catch (e) {
      setProblems(Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d) : [e.message]);
    }
  };

  return html`
    <section class="card">
      <h2>Duel replay</h2>
      <p class="muted">Simulates one fight with the real combat engine and plays its replay on the overlay.
        No duel is recorded, no cards are burned, and no chat message is sent.</p>
      <div class="balance-grid">
        ${contenders.map((c, i) => html`
          <${ContenderEditor} key=${i} contender=${c} catalog=${catalog}
            onChange=${(change) => update(i, change)} />`)}
      </div>
      <div class="row">
        <span class="muted">Load player:</span>
        <${PlayerImport} label="Load into fighter 1..." onImport=${(c) => update(0, { ...c, name: c.name || "Fighter 1" })} />
        <${PlayerImport} label="Load into fighter 2..." onImport=${(c) => update(1, { ...c, name: c.name || "Fighter 2" })} />
      </div>
      <div class="row">
        <label>Seed <input class="count" type="number" placeholder="random" value=${seed}
          onInput=${(e) => setSeed(e.target.value)} /></label>
        <${ActionButton} action=${play} disabled=${!unique}>Play on overlay<//>
      </div>
      ${!unique && html`<p class="error">Both fighters need a unique name.</p>`}
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p}</li>`)}</ul>`}
      ${result && html`<p class="notice">Played duel (seed ${result.seed}, ${result.duration.toFixed(1)}s): ${result.winner ? html`<b>${result.winner}</b> wins` : "draw"}.</p>`}
    </section>`;
}
