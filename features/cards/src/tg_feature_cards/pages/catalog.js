// The cards feature's Card catalog page in the admin area: create collections and edit what is
// in them. The API (collections/api.py) reads and writes the collection's folder; changes
// apply when the system restarts.
//
// Cards have an editor of their own: common fields, weapon stats and character stats have
// inputs, and so do the name and description of a passive; rules (triggers and effects) of
// traits and passives and a character's slot groups are edited as JSON. Everything else
// (credits, packs, rarities, types) is the kit's schema form. The packs' channel point rewards
// are not part of the collection: their tab (rewards.js) loads and saves on its own.

import { html, useState, useEffect, useMemo, api, useLeaveGuard, ActionButton, loadStyles } from "/static/player.js";
import { SchemaForm, firstUnreadable } from "/static/common/form/form.js";
import { NumberField } from "./fields.js";
import { Rewards } from "./rewards.js";
import { API, CollectionActions, ImageField, ImportCollection, errorText } from "./sharing.js";

loadStyles("/f/cards/admin-tools.css");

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
  const [list, setList] = useState(null);
  const [selected, setSelected] = useState(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [revision, setRevision] = useState(0); // loads the open collection afresh with each
  const reload = () => api("GET", API).then((data) => { setList(data); setError(""); return data; })
    .catch((e) => setError(errorText(e)));
  useEffect(() => {
    reload().then((data) => { if (data?.collections.length) setSelected(data.collections[0].id); });
  }, []);
  useLeaveGuard(() => unsaved.collection || unsaved.rewards);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!list) return html`<p class="muted">Loading…</p>`;
  const created = async (id) => { await reload(); setSelected(id); setMessage(""); };
  const imported = async ({ id, replaced }, name) => {
    await reload();
    setSelected(id);
    setRevision(revision + 1);
    setMessage(`${name} was ${replaced ? `updated. The old folder is kept in ${replaced}.` : "installed."} Restart the system in the manager.`);
  };
  const removed = async (text) => {
    const data = await reload();
    setSelected(data?.collections[0]?.id ?? null);
    setMessage(text);
  };
  return html`
    <section class="card">
      <h2>Collections</h2>
      ${!list.set_up && html`<p class="notice">Nobody can play yet: the game needs an enabled collection with at least
        one character. Create, import or enable a collection, then restart the system in the manager.</p>`}
      ${message && html`<p class="notice" role="status">${message}</p>`}
      <div class="row collections">
        ${list.collections.map((c) => html`
          <button key=${c.id} class=${c.id === selected ? "" : "ghost"} aria-pressed=${c.id === selected}
            onClick=${() => { if (c.id !== selected && mayLeave()) setSelected(c.id); }}>
            ${c.name} <span class="small">${c.error ? "⚠ invalid" : `${c.cards} cards, ${c.packs} packs`}${!c.enabled && ", not enabled"}${c.restart_needed && ", restart needed"}</span>
          </button>`)}
      </div>
      <${NewCollection} onCreated=${created} />
      <${ImportCollection} mayLeave=${mayLeave} onImported=${imported} />
    </section>
    ${selected && html`<${CollectionPage} key=${`${selected}:${revision}`} id=${selected} onSaved=${reload} onRemoved=${removed} />`}`;
}

// Whether the open collection has changes that would be lost; set while rendering.
const unsaved = { collection: false, rewards: false };
const mayLeave = () => !(unsaved.collection || unsaved.rewards) || window.confirm("Discard the unsaved changes?");

function NewCollection({ onCreated }) {
  const [id, setId] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const create = async () => {
    if (!mayLeave()) return;
    try {
      await api("POST", API, { id, name });
      setId(""); setName(""); setError("");
      await onCreated(id);
    } catch (e) {
      setError(errorText(e));
    }
  };
  return html`
    <details class="new-collection">
      <summary>New collection</summary>
      <div class="row">
        <input aria-label="Collection name" placeholder="Name" value=${name} onInput=${(e) => setName(e.target.value)} />
        <input aria-label="Collection id" placeholder="id, e.g. western" pattern="[a-z0-9_]+" value=${id}
          onInput=${(e) => setId(e.target.value)} />
        <${ActionButton} action=${create} disabled=${!/^[a-z0-9_]+$/.test(id) || !name.trim()}>Create<//>
      </div>
      <p class="muted small">The id (a–z, 0–9, _) is part of every card's id and can't be changed later.</p>
      ${error && html`<p class="error">${error}</p>`}
    </details>`;
}

function CollectionPage({ id, onSaved, onRemoved }) {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState("");
  const [tab, setTab] = useState("cards");
  const [revision, setRevision] = useState(0); // the rewards load again with each
  const [drafts, setDrafts] = useState({}); // pack id -> its changed reward, null: none
  const [unopened, setUnopened] = useState(0); // packs nobody can open
  unsaved.rewards = Object.keys(drafts).length > 0;
  const reload = () => api("GET", `${API}/${id}`)
    .then((data) => { setLoaded(data); setError(""); setRevision((n) => n + 1); })
    .catch((e) => setError(errorText(e)));
  useEffect(() => { reload(); return () => { unsaved.collection = unsaved.rewards = false; }; }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!loaded) return html`<p class="muted">Loading…</p>`;
  return html`
    <${Editor} key=${loaded.version} loaded=${loaded} tab=${tab} setTab=${setTab} onRemoved=${onRemoved}
      unopened=${unopened} reload=${async () => { await reload(); await onSaved(); }} />
    <${Rewards} id=${id} enabled=${loaded.enabled} revision=${revision} shown=${tab === "rewards"}
      drafts=${drafts} setDrafts=${setDrafts} setUnopened=${setUnopened} />`;
}

function Editor({ loaded, reload, tab, setTab, onRemoved, unopened }) {
  const [images, setImages] = useState(loaded.images);
  const [collection, setCollection] = useState(() => clone(loaded.collection));
  const [generation, setGeneration] = useState(0); // the form starts afresh with each
  const [result, setResult] = useState(null);
  const [jsonErrors, setJsonErrors] = useState({});
  const { cards = [], ...rest } = collection;
  const setCards = (next) => setCollection((current) => ({ ...current, cards: next }));

  const changed = JSON.stringify(collection) !== JSON.stringify(loaded.collection);
  unsaved.collection = changed;
  const ids = cards.map((c) => c.id);
  const removedOwned = Object.keys(loaded.owned)
    .filter((id) => (loaded.collection.cards || []).some((c) => c.id === id) && !ids.includes(id));
  const problems = result?.problems || [];
  const isCardProblem = (p) => p.path[0] === "cards" && typeof p.path[1] === "number";
  const formErrors = useMemo(() => problems.filter((p) => !isCardProblem(p)), [result]);

  const save = async () => {
    try {
      const saved = await api("PUT", `${API}/${loaded.id}`, { collection, version: loaded.version });
      setResult(saved);
      if (saved.outcome === "saved") await reload();
    } catch (e) {
      setResult({ outcome: "invalid", message: errorText(e), problems: [] });
    }
  };
  const discard = () => {
    setCollection(clone(loaded.collection)); setResult(null); setJsonErrors({}); setGeneration(generation + 1);
  };
  const reorder = (rarities) => { setCollection({ ...collection, rarities }); setGeneration(generation + 1); };
  const unreadable = Object.keys(jsonErrors).length > 0 || firstUnreadable(rest);

  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">${collection.name || loaded.id}</h2>
        ${changed && html`<span class="muted">Unsaved changes</span>`}
        <button class="ghost" disabled=${!changed} onClick=${discard}>Discard</button>
        <${ActionButton} action=${save} disabled=${!changed || unreadable}>Save<//>
      </div>
      <${CollectionActions} loaded=${loaded} changed=${changed} reload=${reload} onRemoved=${onRemoved} />
      <p class="muted">Stored in <code>${loaded.folder}</code>. The game uses changes after a
        system restart in the manager. Changing a card's <b>id</b> or deleting it orphans copies players own.</p>
      ${loaded.error && html`<p class="error">The saved collection is invalid right now: ${loaded.error}</p>`}
      ${loaded.restart_needed && html`<p class="notice">${loaded.enabled ? "Saved changes aren't running yet" : "Still running until the next restart"}: restart the system in the manager.</p>`}
      ${!loaded.enabled && html`<p class="notice">Not enabled: its cards and packs aren't part of the game.</p>`}
      ${result && html`<${SaveResult} result=${result} other=${formErrors} />`}
      ${removedOwned.length > 0 && html`<p class="notice">Removing ${removedOwned.join(", ")}: players own copies of them.</p>`}
      <div class="row" role="tablist">
        ${[["cards", "Cards"], ["rest", "Packs, rarities and credits"]].map(([key, label]) => html`
          <button role="tab" aria-selected=${tab === key} class=${tab === key ? "" : "ghost"} onClick=${() => setTab(key)}>
            ${label}${problems.some((p) => isCardProblem(p) === (key === "cards")) && html` <span class="error">!</span>`}
          </button>`)}
        <button role="tab" aria-selected=${tab === "rewards"} class=${tab === "rewards" ? "" : "ghost"} onClick=${() => setTab("rewards")}>
          Rewards${unopened > 0 && html` <span class="small">(${unopened} ${unopened === 1 ? "pack" : "packs"} without)</span>`}
        </button>
      </div>
    </section>
    ${tab === "cards"
      ? html`<${Cards} key=${generation} cards=${cards} setCards=${setCards} rest=${rest} loaded=${loaded} images=${images} setImages=${setImages}
          problems=${problems.filter(isCardProblem)} setJsonErrors=${setJsonErrors} />`
      : tab === "rest" && html`
        <section class="card">
          <${PackImages} packs=${rest.packs || []} loaded=${loaded} images=${images} setImages=${setImages}
            onChange=${(packs) => { setCollection({ ...collection, packs }); setGeneration(generation + 1); }} />
          <${RarityOrder} rarities=${rest.rarities || {}} onChange=${reorder} />
          <${SchemaForm} key=${generation} schema=${loaded.json_schema} value=${rest} errors=${formErrors}
            onChange=${(next) => setCollection((current) => ({ ...next, ...(current.cards && { cards: current.cards }) }))} />
        </section>`}`;
}

// The order of the rarities matters (common to rare), but the form's tables can't be sorted.
function RarityOrder({ rarities, onChange }) {
  const keys = Object.keys(rarities);
  if (keys.length < 2) return null;
  const move = (index, step) => {
    const next = [...keys];
    [next[index], next[index + step]] = [next[index + step], next[index]];
    onChange(Object.fromEntries(next.map((key) => [key, rarities[key]])));
  };
  return html`
    <p>Rarities from most common to rarest:</p>
    <div class="chips">
      ${keys.map((key, i) => {
        const name = rarities[key]?.name || key;
        return html`
          <span class="chip" key=${key} style=${{ borderColor: rarities[key]?.color }}>
            <button class="ghost" disabled=${i === 0} title=${`Move ${name} left`} onClick=${() => move(i, -1)}>‹</button>
            ${name}
            <button class="ghost" disabled=${i === keys.length - 1} title=${`Move ${name} right`} onClick=${() => move(i, 1)}>›</button>
          </span>`;
      })}
    </div>`;
}

function PackImages({ packs, onChange, ...field }) {
  if (!packs.length) return null;
  const set = (index) => (image) => onChange(packs.map((p, i) => (i === index ? { ...p, image } : p)));
  return html`
    <p>Images of the packs:</p>
    <div class="fields">
      ${packs.map((pack, i) => html`
        <label>${pack.name || pack.id}</label>
        <${ImageField} ...${field} label=${`Image of ${pack.name || pack.id}`} value=${pack.image} onChange=${set(i)} />`)}
    </div>`;
}

function Cards({ cards, setCards, rest, loaded, images, setImages, problems, setJsonErrors }) {
  const [selected, setSelected] = useState(0);
  const [query, setQuery] = useState("");
  const [kind, setKind] = useState("all");
  const original = useMemo(
    () => Object.fromEntries((loaded.collection.cards || []).map((c) => [c.id, JSON.stringify(c)])), [loaded]);
  const lists = {
    ...loaded, rarities: rest.rarities || {}, weapon_types: rest.weapon_types || [], action_types: rest.action_types || [],
  };
  const ids = cards.map((c) => c.id);
  const problemsAt = (index) => problems.filter((p) => p.path[1] === index);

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
  return html`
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
              <span class="dot" style=${{ background: lists.rarities[c.rarity]?.color || "#888" }}></span>
              <span class="grow">${c.name}</span>
              ${original[c.id] !== JSON.stringify(c) && html`<span class="changed" title="Changed">●</span>`}
              ${problemsAt(index).length > 0 && html`<span class="error" title="Has problems">!</span>`}
              <span class="muted small">${loaded.kind_names[c.kind]}</span>
            </button>`)}
        </div>
        <div class="row">
          <select value="" onChange=${(e) => { const k = e.target.value; e.target.value = ""; if (k) add(blank(k, lists, ids)); }}>
            <option value="">New card…</option>
            ${Object.entries(loaded.kind_names).map(([k, name]) => html`<option value=${k}>${name}</option>`)}
          </select>
        </div>
      </section>
      ${card ? html`
        <section class="card">
          <${CardForm} key=${selected} card=${card} loaded=${lists} images=${images} setImages=${setImages} update=${update}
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
    stale: result.message || "The settings changed meanwhile. Load it again.",
    invalid: result.message || "Not saved: some values are invalid.",
  }[result.outcome];
  const good = result.outcome === "saved" || result.outcome === "unchanged";
  return html`
    <p class=${good ? "notice" : "error"}>${text}</p>
    ${other.length > 0 && html`<ul class="error">${other.map((p) => html`<li>${p.path.join(".")}: ${p.message}</li>`)}</ul>`}`;
}

function CardForm({ card, loaded, images, setImages, update, problems, setJsonError }) {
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
        <${NumberField} min="1" step="1" value=${"size" in card ? card.size : 1} onChange=${num("size")} />`}
      <label>Weight</label>
      <${NumberField} min="0" value=${"weight" in card ? card.weight : 1} onChange=${num("weight")} />
      <span class="hint">Relative chance among cards of the same rarity in a pack</span>
      <label>Description</label>
      <textarea rows="2" value=${card.description || ""} onInput=${str("description")}></textarea>
      <label>Image</label>
      <${ImageField} loaded=${loaded} images=${images} setImages=${setImages} label="Image" value=${card.image}
        onChange=${(image) => update({ image })} />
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
    <textarea rows="2" aria-label="Passive text" value=${passive.description || ""} onInput=${text("description")}></textarea>
    <label>Passive rules (JSON)</label>
    <${JsonListEditor} value=${passive.rules} onChange=${(rules) => onChange({ ...passive, rules })} setError=${setError} />
    <span class="hint">Like a trait's rules; "max_fires" limits a rule per fight.${weapon && " Only for this weapon, unless a rule or effect has \"any_weapon\": true."}</span>`;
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
