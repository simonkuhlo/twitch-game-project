// The cards feature's Card catalog page in the admin area: edit the cards of
// config/features/cards.toml. The manager saves them (keeping comments and checking them like
// its settings page does); they apply when the system restarts.
//
// Common fields, weapon stats and character stats have their own inputs, and so do the name and
// description of a passive; rules (triggers and effects) of traits and passives and a character's slot groups are edited as JSON. The manager's
// settings page offers a form for those too.

import { html, useState, useEffect, useMemo, api, ActionButton, loadStyles } from "/static/player.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin/catalog/edit";
const WEAPON_FIELDS = [
  ["damage", "Damage", "Base damage of a hit"],
  ["accuracy", "Accuracy %", "Part of the hit chance (0–100)"],
  ["cycle_time", "Cycle time (s)", "Seconds after a shot before the weapon is ready again"],
  ["reload_time", "Reload time (s)", "Seconds to reload once the loaded ammo is used up"],
  ["max_loaded_ammo", "Ammo", "Shots before a reload; 0: never reloads"],
  ["crit_multiplier", "Crit multiplier", "Damage multiplier of a critical hit (≥ 1)"],
];
const STAT_FIELDS = [
  ["max_health", "Max health", "Health at the start of a fight (> 0)"],
  ["accuracy", "Accuracy %", "Part of every weapon's hit chance (0–100)"],
  ["crit_chance", "Crit chance %", "Chance that a hit is critical (0–100)"],
  ["action_rate", "Action rate (s)", "Seconds between two actions (> 0)"],
];
// What a new passive starts with: valid, so the card can be saved right away.
const BLANK_RULES = [{ on: "hit", effects: [{ type: "modify", stat: "crit_chance", add: 1 }] }];
const KINDS = ["weapon", "trait", "burn_trait", "character"];

export function AdminPage() {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState("");
  const reload = () => api("GET", API).then((data) => { setLoaded(data); setError(""); }).catch((e) => setError(e.message));
  useEffect(() => { reload(); }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!loaded) return html`<p class="muted">Loading…</p>`;
  return html`<${Editor} key=${loaded.version} loaded=${loaded} reload=${reload} />`;
}

function Editor({ loaded, reload }) {
  const [cards, setCards] = useState(() => clone(loaded.cards));
  const [selected, setSelected] = useState(0);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");
  const [result, setResult] = useState(null);
  const [jsonErrors, setJsonErrors] = useState({});

  const original = useMemo(() => Object.fromEntries(loaded.cards.map((c) => [c.id, JSON.stringify(c)])), [loaded]);
  const changed = JSON.stringify(cards) !== JSON.stringify(loaded.cards);
  const ids = cards.map((c) => c.id);
  const removedOwned = Object.keys(loaded.owned).filter((id) => original[id] && !ids.includes(id) && loaded.owned[id] > 0);
  const problemsAt = (index) => (result?.problems || []).filter((p) => p.path[0] === "cards" && p.path[1] === index);
  const otherProblems = (result?.problems || []).filter((p) => !(p.path[0] === "cards" && typeof p.path[1] === "number"));

  const shown = cards
    .map((card, index) => ({ card, index }))
    .filter(({ card }) => kind === "all" || card.kind === kind)
    .filter(({ card }) => !query || `${card.name} ${card.id}`.toLowerCase().includes(query.toLowerCase()));
  const card = cards[selected];

  const update = (change) => setCards(cards.map((c, i) => (i === selected ? { ...c, ...change } : c)));
  const add = (newCard) => { setCards([...cards, newCard]); setSelected(cards.length); };
  const remove = () => {
    const owned = loaded.owned[card.id] || 0;
    const warn = owned ? ` Players own ${owned} copies; they will be kept but ignored.` : "";
    if (!window.confirm(`Delete ${card.name}?${warn}`)) return;
    setCards(cards.filter((_, i) => i !== selected));
    setSelected(Math.max(0, selected - 1));
  };
  const save = async () => {
    const saved = await api("PUT", API, { cards, version: loaded.version });
    setResult(saved);
    if (saved.outcome === "saved" || saved.outcome === "unchanged") reload();
  };

  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">Card catalog</h2>
        ${changed && html`<span class="muted">Unsaved changes</span>`}
        <button class="ghost" disabled=${!changed} onClick=${() => { setCards(clone(loaded.cards)); setResult(null); }}>Discard</button>
        <${ActionButton} action=${save} disabled=${!changed || loaded.locked || Object.keys(jsonErrors).length > 0}>Save<//>
      </div>
      <p class="muted">Saved to <code>config/features/cards.toml</code>; the game uses the changes after a system
        restart in the manager. Changing a card's <b>id</b> or deleting it orphans copies players own.</p>
      ${loaded.locked && html`<p class="error">The cards are set in cards.local.toml or an environment variable; edit them there.</p>`}
      ${loaded.error && html`<p class="error">The saved settings are invalid right now: ${loaded.error}</p>`}
      ${loaded.restart_needed && html`<p class="notice">Saved changes aren't running yet: restart the system in the manager.</p>`}
      ${result && html`<${SaveResult} result=${result} other=${otherProblems} />`}
      ${removedOwned.length > 0 && html`<p class="notice">Removing ${removedOwned.join(", ")}: players own copies of them.</p>`}
    </section>
    <div class="catalog">
      <section class="card">
        <div class="row">
          <input type="search" class="grow" placeholder="Search" value=${query} onInput=${(e) => setQuery(e.target.value)} />
          <select value=${kind} onChange=${(e) => setKind(e.target.value)}>
            <option value="all">All kinds</option>
            ${Object.entries(loaded.kind_names).map(([k, name]) => html`<option value=${k}>${name}</option>`)}
          </select>
        </div>
        <div class="list">
          ${shown.map(({ card: c, index }) => html`
            <button key=${index} class=${index === selected ? "picked" : "ghost"} onClick=${() => setSelected(index)}>
              <span class="dot" style=${{ background: loaded.rarities[c.rarity]?.color || "#888" }}></span>
              <span class="grow">${c.name}</span>
              ${original[c.id] !== JSON.stringify(c) && html`<span class="changed" title="Changed">●</span>`}
              ${problemsAt(index).length > 0 && html`<span class="error" title="Has problems">!</span>`}
              <span class="muted small">${loaded.kind_names[c.kind]}</span>
            </button>`)}
        </div>
        <div class="row">
          <select value="" onChange=${(e) => { const k = e.target.value; e.target.value = ""; if (k) add(blank(k, loaded, ids)); }}>
            <option value="">New card…</option>
            ${Object.entries(loaded.kind_names).map(([k, name]) => html`<option value=${k}>${name}</option>`)}
          </select>
        </div>
      </section>
      ${card ? html`
        <section class="card">
          <${CardForm} key=${selected} card=${card} loaded=${loaded} update=${update}
            problems=${problemsAt(selected)}
            setJsonError=${(field) => (message) => setJsonErrors((errors) => withError(errors, `${selected}.${field}`, message))} />
          <div class="row">
            <button class="ghost" onClick=${() => add({ ...clone(card), id: freshId(card.id, ids), name: `${card.name} (copy)` })}>Duplicate</button>
            <button class="danger" onClick=${remove}>Delete</button>
          </div>
        </section>`
        : html`<section class="card"><p class="muted">No card selected.</p></section>`}
    </div>`;
}

function SaveResult({ result, other }) {
  const text = {
    saved: "Saved. Restart the system in the manager to use the new catalog.",
    unchanged: "Nothing changed.",
    stale: result.message || "The settings changed meanwhile. Reload the page.",
    invalid: result.message || "Not saved: some values are invalid.",
  }[result.outcome];
  const good = result.outcome === "saved" || result.outcome === "unchanged";
  return html`
    <p class=${good ? "notice" : "error"}>${text}</p>
    ${other.length > 0 && html`<ul class="error">${other.map((p) => html`<li>${p.path.join(".")}: ${p.message}</li>`)}</ul>`}`;
}

function CardForm({ card, loaded, update, problems, setJsonError }) {
  const num = (key) => (value) => update({ [key]: value });
  const str = (key) => (e) => update({ [key]: e.target.value });
  const weapon = card.kind === "weapon";
  const trait = card.kind === "trait" || card.kind === "burn_trait";
  const character = card.kind === "character";
  const dps = weapon ? damagePerSecond(card) : null;
  const stat = (key) => (value) => update({ stats: { ...card.stats, [key]: value } });
  return html`
    ${problems.length > 0 && html`
      <ul class="error">${problems.map((p) => html`<li>${p.path.slice(2).filter((x) => typeof x === "string" && !KINDS.includes(x)).join(".") || "card"}: ${p.message}</li>`)}</ul>`}
    <div class="fields">
      <label>Id</label>
      <input value=${card.id} onInput=${str("id")} />
      ${loaded.owned[card.id] > 0 && html`<span class="hint">Players own ${loaded.owned[card.id]} copies; a new id orphans them.</span>`}
      <label>Name</label>
      <input value=${card.name} onInput=${str("name")} />
      <label>Kind</label>
      <span>${loaded.kind_names[card.kind]}${trait && html`
        <select style=${{ marginLeft: "8px" }} value=${card.kind} onChange=${str("kind")}>
          <option value="trait">${loaded.kind_names.trait}</option>
          <option value="burn_trait">${loaded.kind_names.burn_trait}</option>
        </select>`}</span>
      <label>Rarity</label>
      <select value=${card.rarity} onChange=${str("rarity")}>
        ${Object.entries(loaded.rarities).map(([key, r]) => html`<option value=${key}>${r.name}</option>`)}
      </select>
      ${!character && html`
        <label>Size</label>
        <${NumberField} min="1" step="1" value=${card.size} onChange=${num("size")} />`}
      <label>Weight</label>
      <${NumberField} min="0" value=${card.weight} onChange=${num("weight")} />
      <span class="hint">Relative chance among cards of the same rarity in a pack</span>
      <label>Description</label>
      <textarea rows="2" value=${card.description} onInput=${str("description")}></textarea>
      <label>Image</label>
      <span class="row">
        <input class="grow" value=${card.image || ""} placeholder="default for the kind"
          onInput=${(e) => update({ image: e.target.value || null })} />
        ${card.image && html`<img class="preview" src=${`/f/cards/assets/${card.image}`} alt="" />`}
      </span>
      <span class="hint">Relative to the feature's assets folder, e.g. images/my_card.svg</span>
      ${weapon && html`
        <label>Weapon type</label>
        <${Choice} value=${card.weapon_type} options=${loaded.weapon_types} onChange=${str("weapon_type")} />
        <label>Action type</label>
        <${Choice} value=${card.action_type} options=${loaded.action_types} onChange=${str("action_type")} />
        ${WEAPON_FIELDS.map(([key, label, hint]) => html`
          <label title=${hint}>${label}</label>
          <${NumberField} value=${card[key]} onChange=${num(key)} title=${hint} />`)}
        <label>≈ Damage/second</label>
        <span class="muted">${dps === null ? "–" : dps.toFixed(1)} (before accuracy, crits, traits and passives)</span>`}
      ${trait && html`
        <label>Rules (JSON)</label>
        <${JsonListEditor} value=${card.rules || []} onChange=${(rules) => update({ rules })} setError=${setJsonError("rules")} />`}
      ${character && html`
        ${STAT_FIELDS.map(([key, label, hint]) => html`
          <label title=${hint}>${label}</label>
          <${NumberField} value=${card.stats?.[key]} onChange=${stat(key)} title=${hint} />`)}
        <label>Slot groups (JSON)</label>
        <${JsonListEditor} value=${card.slots || []} onChange=${(slots) => update({ slots })} setError=${setJsonError("slots")} />
        <span class="hint">Each { "id", "name", "amount", "kinds" }; kinds empty: any weapon or trait</span>`}
      ${(weapon || character) && html`
        <${PassiveFields} passive=${card.passive} weapon=${weapon} setError=${setJsonError("passive")}
          onChange=${(passive) => update({ passive })} />`}
    </div>`;
}

function PassiveFields({ passive, weapon, onChange, setError }) {
  if (!passive) {
    const add = () => onChange({ name: "New passive", description: "", rules: BLANK_RULES });
    return html`
      <label>Passive</label>
      <span><button class="ghost" onClick=${add}>Add a passive</button></span>`;
  }
  const remove = () => { setError(null); onChange(null); };
  const text = (key) => (e) => onChange({ ...passive, [key]: e.target.value });
  return html`
    <label>Passive</label>
    <span class="row">
      <input class="grow" aria-label="Passive name" value=${passive.name} onInput=${text("name")} />
      <button class="ghost" onClick=${remove}>Remove</button>
    </span>
    <label>Passive text</label>
    <textarea rows="2" aria-label="Passive text" value=${passive.description} onInput=${text("description")}></textarea>
    <label>Passive rules (JSON)</label>
    <${JsonListEditor} value=${passive.rules} onChange=${(rules) => onChange({ ...passive, rules })} setError=${setError} />
    <span class="hint">Like a trait's rules; "max_fires" limits a rule per fight.${weapon && " Only for this weapon, unless a rule or effect has \"any_weapon\": true."}</span>`;
}

// A number box that keeps the text as typed: writing the parsed number back on every keystroke
// would drop a trailing "." (typing 1.5 gave 15). Shows the card's value again when it changes
// from outside, e.g. after Discard.
function NumberField({ value, onChange, step = "any", ...rest }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const shown = parseNumber(text) === (value ?? null) ? text : value == null ? "" : String(value);
  const input = (e) => {
    setText(e.target.value);
    onChange(parseNumber(e.target.value));
  };
  return html`<input type="number" step=${step} value=${shown} onInput=${input} ...${rest} />`;
}

function Choice({ value, options, onChange }) {
  if (options.length === 0) return html`<input value=${value} onInput=${onChange} />`;
  return html`
    <select value=${value} onChange=${onChange}>
      ${!options.includes(value) && html`<option value=${value}>${value}</option>`}
      ${options.map((o) => html`<option value=${o}>${o}</option>`)}
    </select>`;
}

function JsonListEditor({ value, onChange, setError }) {
  const [text, setText] = useState(JSON.stringify(value, null, 2));
  const [error, setLocalError] = useState("");
  const edit = (value) => {
    setText(value);
    try {
      const parsed = JSON.parse(value);
      if (!Array.isArray(parsed)) throw new Error("must be a list [...]");
      setLocalError(""); setError(null);
      onChange(parsed);
    } catch (e) {
      setLocalError(e.message); setError(e.message);
    }
  };
  return html`
    <span>
      <textarea value=${text} onInput=${(e) => edit(e.target.value)} spellcheck="false"></textarea>
      ${error && html`<span class="error small">${error}</span>`}
    </span>`;
}

// --- helpers -------------------------------------------------------------------

const clone = (value) => JSON.parse(JSON.stringify(value));
const parseNumber = (text) => (text === "" ? null : Number(text));

function withError(errors, index, message) {
  const next = { ...errors };
  if (message) next[index] = message; else delete next[index];
  return next;
}

function freshId(base, ids) {
  let id = `${base}_copy`, k = 2;
  while (ids.includes(id)) id = `${base}_copy${k++}`;
  return id;
}

function blank(kind, loaded, ids) {
  const base = {
    id: freshId("new_card", ids).replace("_copy", ""), name: "New card",
    rarity: Object.keys(loaded.rarities)[0], weight: 1, description: "", image: null, kind,
  };
  if (kind === "character") {
    return {
      ...base, stats: { max_health: 100, accuracy: 80, crit_chance: 10, action_rate: 1 },
      slots: [{ id: "weapons", name: "Weapons", amount: 3, kinds: ["weapon"] }],
    };
  }
  if (kind !== "weapon") return { ...base, size: 1, rules: [] };
  return {
    ...base, size: 1, weapon_type: loaded.weapon_types[0] || "", action_type: loaded.action_types[0] || "",
    damage: 10, accuracy: 70, cycle_time: 1, reload_time: 2, max_loaded_ammo: 6, crit_multiplier: 2,
  };
}

// Damage per second over a full magazine: shots × damage / (time for those shots + reload).
function damagePerSecond(card) {
  const { damage, cycle_time: cycle, reload_time: reload, max_loaded_ammo: ammo } = card;
  if (![damage, cycle, reload, ammo].every((v) => typeof v === "number")) return null;
  if (ammo === 0) return cycle > 0 ? damage / cycle : null;
  const time = ammo * cycle + reload;
  return time > 0 ? (ammo * damage) / time : null;
}
