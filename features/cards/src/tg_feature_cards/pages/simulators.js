// The cards feature's Simulators page in the admin area: play pack-open and duel replays on
// the overlay without touching player data, to test styling and animations. Each has a tab with
// an address of its own: <base>/pack and <base>/duel.

import { html, useState, useEffect, api, pathBelow, useLocation, ActionButton, loadStyles } from "/static/player.js";
import { SchemaForm } from "/static/common/form/form.js";
import { ContenderEditor, PlayerImport } from "./contenders.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin";

const TABS = [["pack", "Pack opening", PackSimulator], ["duel", "Duel replay", DuelSimulator]];

export function AdminPage({ base }) {
  const { path } = useLocation();
  const [catalog, setCatalog] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api("GET", `${API}/catalog`).then(setCatalog).catch((e) => setError(e.message)); }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!catalog) return html`<p class="muted">Loading...</p>`;
  const wanted = pathBelow(path, base)[0];
  const current = TABS.some(([key]) => key === wanted) ? wanted : TABS[0][0];
  return html`
    <section class="card">
      <h2>Simulators</h2>
      <nav class="tab-links" aria-label="Simulators">
        ${TABS.map(([key, title]) => html`
          <a href=${`${base}/${key}`} aria-current=${key === current ? "page" : undefined}>${title}</a>`)}
      </nav>
    </section>
    ${TABS.map(([key, , Simulator]) => html`
      <div key=${key} hidden=${key !== current}><${Simulator} catalog=${catalog} /></div>`)}`; // both stay, with what was entered
}

function PackSimulator({ catalog }) {
  const [viewer, setViewer] = useState("Preview");
  const [pack, setPack] = useState(catalog.packs[0]?.id || "");
  const [cards, setCards] = useState([]);
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");
  const byId = Object.fromEntries(catalog.all_cards.map((c) => [c.id, c]));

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

const SIDES = ["Left side", "Right side"];
const FIGHTERS = "tgame.cards.simulator.sides";

// The fighters set up last time in this browser; without cards that are gone since then.
function savedSides(catalog) {
  try {
    const sides = JSON.parse(localStorage.getItem(FIGHTERS));
    if (sides.length !== 2 || sides.some((side) => side.length === 0)) return null;
    const cards = new Set(catalog.cards.map((c) => c.id));
    const characters = new Set(catalog.characters.map((c) => c.id));
    return sides.map((side) => side.slice(0, catalog.max_per_side).map((f) => ({
      name: String(f.name),
      character: characters.has(f.character) ? f.character : catalog.characters[0].id,
      cards: f.cards.filter((id) => cards.has(id)),
    })));
  } catch {
    return null;
  }
}

const randomFighters = (count) => api("GET", `${API}/simulate/fighters?count=${count}`);

function DuelSimulator({ catalog }) {
  const empty = { character: catalog.characters[0].id, cards: [] };
  const [saved] = useState(() => savedSides(catalog));
  const [sides, setSides] = useState(saved || [[{ ...empty, name: "Fighter 1" }], [{ ...empty, name: "Fighter 2" }]]);
  const [seed, setSeed] = useState("");
  const [result, setResult] = useState(null);
  const [problems, setProblems] = useState([]);
  const replay = useReplayOptions();
  useEffect(() => localStorage.setItem(FIGHTERS, JSON.stringify(sides)), [sides]);

  const names = sides.flat().map((f) => f.name.trim());
  const unique = new Set(names).size === names.length && names.every(Boolean);
  // Always from the latest state: random fighters and players arrive a moment later.
  const changeSide = (s, change) =>
    setSides((now) => now.map((side, i) => (i === s ? change(side, now) : side)));
  const update = (s, f, change) =>
    changeSide(s, (side) => side.map((fighter, i) => (i === f ? { ...fighter, ...change } : fighter)));
  const add = (s, fighter) => changeSide(s, (side, now) =>
    side.length < catalog.max_per_side ? [...side, { ...fighter, name: freeName(now, fighter.name) }] : side);

  // Names stay, so only who they are and what they carry changes.
  const randomize = async (which) => {
    const random = await randomFighters(which.reduce((sum, s) => sum + sides[s].length, 0));
    setSides((now) => now.map((side, s) =>
      which.includes(s) ? side.map((fighter) => ({ ...fighter, ...random.shift() })) : side));
  };
  useEffect(() => { if (!saved) randomize([0, 1]).catch(() => {}); }, []);

  const play = async () => {
    setProblems([]);
    try {
      const body = { sides: sides.map((side) => side.map((f) => ({ ...f, name: f.name.trim() }))) };
      if (seed !== "") body.seed = Number(seed);
      if (replay.value) body.replay = replay.value;
      replay.setErrors([]);
      setResult(await api("POST", `${API}/simulate/duel`, body));
    } catch (e) {
      if (replay.showErrors(e.detail, ["body", "replay"])) return;
      setProblems(Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d) : [e.message]);
    }
  };

  return html`
    <section class="card">
      <h2>Duel replay</h2>
      <p class="muted">Simulates one fight with the real combat engine and plays its replay on the overlay.
        No duel is recorded, no cards are burned, and no chat message is sent.</p>
      <div class="sides">
        ${sides.map((side, s) => html`
          <div class="side" key=${s}>
            <div class="row">
              <h3>${SIDES[s]}</h3>
              <span class="muted small">${side.length} of ${catalog.max_per_side}</span>
              <span class="grow"></span>
              <${ActionButton} class="small ghost" action=${() => randomize([s])}>Randomize side<//>
            </div>
            ${side.map((fighter, f) => html`
              <${ContenderEditor} key=${f} contender=${fighter} catalog=${catalog}
                onChange=${(change) => update(s, f, change)}
                onRandomize=${async () => update(s, f, (await randomFighters(1))[0])}
                onRemove=${side.length > 1 && (() => changeSide(s, (now) => now.filter((_, i) => i !== f)))} />`)}
            ${side.length < catalog.max_per_side && html`
              <div class="row">
                <button class="small" onClick=${() => add(s, { ...empty, name: "Fighter 1" })}>Add fighter</button>
                <${ActionButton} class="small" action=${async () => add(s, { name: "Fighter 1", ...(await randomFighters(1))[0] })}>Add random fighter<//>
                <${PlayerImport} label="Add a player..." onImport=${(player) => add(s, player)} />
              </div>`}
          </div>`)}
      </div>
      <div class="row">
        <${ActionButton} class="ghost" action=${() => randomize([0, 1])}>Randomize everyone<//>
        <label>Seed <input class="count" type="number" placeholder="random" value=${seed}
          onInput=${(e) => setSeed(e.target.value)} /></label>
        <${ActionButton} action=${play} disabled=${!unique}>Play on overlay<//>
      </div>
      ${!unique && html`<p class="error">Every fighter needs a different name.</p>`}
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p}</li>`)}</ul>`}
      ${result && html`<p class="notice">Played duel (seed ${result.seed}, ${result.duration.toFixed(1)}s): ${result.winners.length ? html`<b>${result.winners.join(", ")}</b> won` : "draw"}.</p>`}
      <${ReplayOptions} replay=${replay} />
    </section>`;
}

// "Fighter 1" -> "Fighter 2" if the first is taken, "Bob" -> "Bob 2".
function freeName(sides, wanted) {
  const taken = new Set(sides.flat().map((f) => f.name.trim()));
  if (!taken.has(wanted)) return wanted;
  const base = wanted.replace(/ \d+$/, "");
  let number = 2;
  while (taken.has(`${base} ${number}`)) number += 1;
  return `${base} ${number}`;
}

// The replay settings being tried out. They start as saved and only change on this page
// until they are saved.
function useReplayOptions() {
  const [loaded, setLoaded] = useState(null); // { replay, json_schema }
  const [value, setValue] = useState(null);
  const [errors, setErrors] = useState([]);
  const [generation, setGeneration] = useState(0); // a new one rebuilds the form's inputs
  const reset = (replay) => { setValue(replay); setErrors([]); setGeneration((n) => n + 1); };
  const load = () => api("GET", `${API}/simulate/replay`).then((data) => { setLoaded(data); reset(data.replay); });
  useEffect(() => { load().catch(() => {}); }, []); // without them, it plays as the system does
  // Puts the server's complaints about the settings at their fields; false if there are none.
  const showErrors = (detail, prefix) => {
    const own = (Array.isArray(detail) ? detail : [])
      .filter((d) => d.loc && prefix.every((part, i) => d.loc[i] === part))
      .map((d) => ({ path: d.loc.slice(prefix.length), message: d.msg }));
    setErrors(own);
    return own.length > 0;
  };
  const changed = loaded !== null && JSON.stringify(value) !== JSON.stringify(loaded.replay);
  return { loaded, value, setValue, errors, setErrors, showErrors, changed, generation, reset, setLoaded };
}

// Whether the overlay's duel look was exported by the combat lab for an older version of the
// replay's data. A template from elsewhere doesn't say, so it is left alone.
function useOldLook(version) {
  const [old, setOld] = useState(false);
  useEffect(() => {
    if (version === undefined) return;
    fetch("/f/cards/assets/cues/duel.html", { cache: "no-store" })
      .then((response) => (response.ok ? response.text() : ""))
      .then((text) => {
        const made = /<!-- combat-lab \{"data_version": (\d+)/.exec(text);
        setOld(made !== null && Number(made[1]) !== version);
      })
      .catch(() => {});
  }, [version]);
  return old;
}

function ReplayOptions({ replay }) {
  const { loaded, value, changed } = replay;
  const oldLook = useOldLook(loaded?.data_version);
  const [message, setMessage] = useState(null); // { text, error }
  if (!loaded) return null;
  const change = (next) => { setMessage(null); replay.setValue(next); };
  const save = async () => {
    setMessage(null);
    try {
      const saved = await api("PUT", `${API}/simulate/replay`, value);
      replay.setLoaded({ ...loaded, replay: saved });
      replay.reset(saved);
      setMessage({ text: "Saved. Real duels use it after a restart of the system." });
    } catch (e) {
      if (!replay.showErrors(e.detail, ["body"])) setMessage({ text: e.message, error: true });
    }
  };
  return html`
    ${oldLook && html`<p class="error">The look in assets/cards/cues/duel.html was made for another version of the game and may show things wrong. Open it in the combat lab and press "Use in game" again.</p>`}
    <details>
      <summary>Replay settings${changed && " (changed, not saved)"}</summary>
      <p class="muted small">Change them and press Play on overlay to try them out. Real duels keep the saved settings. What it looks like is designed in the combat lab.</p>
      <${SchemaForm} key=${replay.generation} schema=${loaded.json_schema} value=${value}
        onChange=${change} errors=${replay.errors} />
      <div class="row">
        <${ActionButton} action=${save} disabled=${!changed}>Save for real duels<//>
        <button class="ghost" disabled=${!changed} onClick=${() => { setMessage(null); replay.reset(loaded.replay); }}>Undo changes</button>
      </div>
      ${message && html`<p class=${message.error ? "error" : "notice"}>${message.text}</p>`}
    </details>`;
}
