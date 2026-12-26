// One card of a collection, existing or new: the form, and next to it the card as players see it.

import { html, useState, navigate, useLocation, Choice } from "/static/player.js";
import { Card } from "../card.js";
import { NumberField } from "../fields.js";
import { PREFERENCES, PassiveEditor, RuleList, withText, withoutLimits } from "./rules.js";
import { AVAILABILITY, availabilityOf } from "./availability.js";
import { EditorHead, Refusal, clone, slug, useDraft, useSave } from "./saving.js";
import { ImageField } from "./sharing.js";
import { SlotTable } from "./slots.js";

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
  ["threat", "Threat", "How likely enemies attack this character, compared to the others on its side", 1],
];

const isFighter = (kind) => kind === "character" || kind === "boss";

export function CardEditor({ id, kind, ...rest }) {
  const { params } = useLocation();
  const cards = rest.loaded.collection.cards || [];
  if (id) {
    const card = cards.find((c) => c.id === id);
    if (!card) return html`<section class="card"><p class="muted">There is no such card.</p></section>`;
    return html`<${Editor} key=${rest.loaded.versions.cards[id]} initial=${card} version=${rest.loaded.versions.cards[id]} ...${rest} />`;
  }
  const copied = cards.find((c) => c.id === params.get("copy") && c.kind === kind);
  return html`<${Editor} initial=${copied ? copyOf(copied, cards) : blank(kind, rest.loaded.collection)} version=${null} ...${rest} />`;
}

function Editor({ initial, version, base, loaded, setImages, reload, onSaved }) {
  const isNew = version === null;
  const [start] = useState(initial); // a new card's start doesn't change with a reload
  const { draft: card, setDraft, changed, discard, generation, leave } = useDraft(start, "the card");
  const [result, save, clear] = useSave();
  const [ownId, setOwnId] = useState(false); // typed, not made from the name
  const cards = loaded.collection.cards || [];
  const owned = loaded.owned[card.id] || 0;
  const update = (values) => setDraft((now) => ({ ...now, ...values }));
  const rename = (name) => update(isNew && !ownId ? { name, id: slug(name, cards.map((c) => c.id)) } : { name });
  const url = `${loaded.url}/cards/${encodeURIComponent(card.id)}`;

  const submit = async () => {
    if (!await save("PUT", url, { item: card, version })) return;
    leave();
    await reload();
    if (isNew) navigate(`${base}/cards/${card.id}`, { replace: true });
    await onSaved(`${card.name} was ${isNew ? "created" : "saved"}.`);
  };
  const remove = async () => {
    const warn = owned ? ` Players own ${owned} ${owned === 1 ? "copy" : "copies"}; they are kept, but can't be used.` : "";
    if (!window.confirm(`Delete ${start.name}?${warn}`)) return;
    if (!await save("DELETE", `${url}?${new URLSearchParams({ version })}`)) return;
    leave();
    navigate(`${base}/cards`);
    await onSaved(`${start.name} was deleted.`);
  };
  return html`
    <section class="card">
      <${EditorHead} title=${isNew ? `New: ${loaded.kind_names[card.kind]}` : start.name} changed=${changed} isNew=${isNew}
        disabled=${!card.id} saveLabel=${isNew ? "Create" : "Save"} onSave=${submit} onDiscard=${() => { discard(); clear(); }}>
        ${!isNew && html`
          <a href=${`${base}/new/${card.kind}?copy=${card.id}`}>Duplicate</a>
          <button class="danger" onClick=${remove}>Delete</button>`}
      <//>
      <${Refusal} result=${result} onReload=${async () => { leave(); await reload(); }} />
      <div class="with-preview" key=${generation}>
        <${CardForm} card=${card} update=${update} rename=${rename} loaded=${loaded} setImages=${setImages} owned=${owned}
          setId=${isNew ? (id) => { setOwnId(true); update({ id }); } : null} saved=${isNew ? null : start} />
        <${Preview} card=${card} loaded=${loaded} />
      </div>
    </section>`;
}

function CardForm({ card, update, rename, setId, loaded, setImages, owned, saved }) {
  const { collection, kind_names: kinds } = loaded;
  const { rarities = {}, weapon_types = [], action_types = [] } = collection;
  const text = (key) => (e) => update({ [key]: e.target.value });
  const number = (key, label, props = {}) => html`
    <${NumberField} aria-label=${label} value=${card[key]} onChange=${(value) => update({ [key]: value })} ...${props} />`;
  const weapon = card.kind === "weapon";
  const character = isFighter(card.kind);
  const trait = !weapon && !character;
  const dps = weapon ? damagePerSecond(card) : null;
  const context = { kind: card.kind, weapon_types, action_types, options: loaded.rule_options };
  const switchKind = (kind) => update({ kind, ...(kind === "burn_trait" && { rules: withoutLimits(card.rules || []) }) });
  return html`
    <div class="grow">
      <div class="fields">
        <label>Name</label>
        <input aria-label="Name" value=${card.name} onInput=${(e) => rename(e.target.value)} />
        <label>Id</label>
        ${setId
          ? html`<input aria-label="Id" pattern="[a-z0-9_]+" value=${card.id} onInput=${(e) => setId(e.target.value)} />
            <span class="hint">a–z, 0–9 and _. Players' copies refer to it, so it can't be changed later.</span>`
          : html`<span><code>${card.id}</code>${owned > 0 && html` <span class="muted small">Players own ${owned} ${owned === 1 ? "copy" : "copies"}</span>`}</span>`}
        ${trait && html`
          <label>Kind</label>
          <${Choice} label="Kind" value=${card.kind} options=${[["trait", kinds.trait], ["burn_trait", kinds.burn_trait]]} onChange=${switchKind} />`}
        <label>Rarity</label>
        <${Pick} label="Rarity" value=${card.rarity} options=${Object.entries(rarities).map(([key, r]) => [key, r.name])} onChange=${(rarity) => update({ rarity })} />
        <label title="Bosses, their allies and the simulators can use every card">Players can</label>
        <${Choice} label="Players can" value=${card.availability || ""} onChange=${(value) => update({ availability: value || undefined })}
          options=${[["", `As the rarity: ${AVAILABILITY.find(([key]) => key === availabilityOf({ rarity: card.rarity }, rarities))[1]}`], ...AVAILABILITY]} />
        ${!character && html`<label>Size</label>${number("size", "Size", { min: 1, step: 1, value: card.size === undefined ? 1 : card.size })}
          <span class="hint">Slots it takes</span>`}
        <label>Weight</label>
        ${number("weight", "Weight", { min: 0, value: card.weight === undefined ? 1 : card.weight })}
        <span class="hint">Relative chance among cards of the same rarity in a pack</span>
        <label>Description</label>
        <textarea aria-label="Description" rows="2" value=${card.description || ""} onInput=${text("description")}></textarea>
        <label>Image</label>
        <${ImageField} loaded=${loaded} images=${loaded.images} setImages=${setImages} label="Image" value=${card.image}
          onChange=${(image) => update({ image })} />
        ${weapon && html`
          <label>Weapon type</label>
          <${Pick} label="Weapon type" value=${card.weapon_type} options=${weapon_types.map((t) => [t, t])} onChange=${(weapon_type) => update({ weapon_type })} />
          <label>Action type</label>
          <${Pick} label="Action type" value=${card.action_type} options=${action_types.map((t) => [t, t])} onChange=${(action_type) => update({ action_type })} />
          ${WEAPON_FIELDS.map(([key, label, hint]) => html`<label title=${hint}>${label}</label>${number(key, label, { title: hint })}`)}
          <label>≈ Damage/second</label>
          <span class="muted">${dps === null ? "–" : dps.toFixed(1)} (before accuracy, crits, traits and passives)</span>`}
        ${character && STAT_FIELDS.map(([key, label, hint, preset]) => html`
          <label title=${hint}>${label}</label>
          <${NumberField} aria-label=${label} title=${hint} value=${card.stats?.[key] === undefined ? preset : card.stats[key]}
            onChange=${(value) => update({ stats: { ...card.stats, [key]: value } })} />`)}
        ${character && html`<${TargetingFields} targeting=${card.targeting} options=${loaded.rule_options.preferences}
          onChange=${(targeting) => update({ targeting })} />`}
      </div>
      ${character && html`
        <h3>Slots</h3>
        <${SlotTable} slots=${card.slots || []} saved=${saved?.slots || []} kinds=${kinds} onChange=${(slots) => update({ slots })} />`}
      ${trait && html`
        <h3>What it does</h3>
        <${RuleList} rules=${card.rules || []} context=${context} onChange=${(rules) => update({ rules })} />`}
      ${!trait && html`
        <h3>Passive</h3>
        <${PassiveEditor} passive=${card.passive} context=${context} onChange=${(passive) => update({ passive })} />`}
    </div>`;
}

/** Whom a character prefers to attack. Without a preference, the card says nothing about it. */
function TargetingFields({ targeting, options, onChange }) {
  const prefer = targeting?.prefer ?? "none";
  return html`
    <label title="Attacks go to a random enemy, by threat. Preferred enemies are more likely.">Prefers to attack</label>
    <${Choice} label="Prefers to attack" value=${prefer} options=${withText(options, PREFERENCES)}
      onChange=${(next) => onChange(next === "none" ? undefined : { ...targeting, prefer: next })} />
    ${prefer !== "none" && html`
      <label title="The threat of preferred enemies is multiplied by this (≥ 1)">Preference strength</label>
      <${NumberField} aria-label="Preference strength" min="1" value=${targeting.strength === undefined ? 5 : targeting.strength}
        onChange=${(strength) => onChange({ ...targeting, strength })} />`}`;
}

/** A dropdown that also shows a value that is not among the options (any more). */
function Pick({ value, options, ...rest }) {
  const known = options.some(([key]) => key === value);
  return html`<${Choice} value=${value} options=${known ? options : [[value, value || "Choose…"], ...options]} ...${rest} />`;
}

// --- preview ---------------------------------------------------------------------------------

function Preview({ card, loaded }) {
  const shown = previewOf(card, loaded);
  const rarity = loaded.collection.rarities?.[card.rarity];
  return html`
    <aside class="card-preview" aria-label="Preview">
      <${Card} card=${shown} rarity=${rarity} />
      <${Card} card=${shown} rarity=${rarity} variant="compact" />
    </aside>`;
}

// The card as the player page's API describes it (CardInfo in player_api.py).
function previewOf(card, loaded) {
  const filled = (table) => Object.fromEntries(Object.entries(table || {}).map(([key, value]) => [key, value ?? "–"]));
  return {
    id: card.id, name: card.name, kind: card.kind, kind_name: loaded.kind_names[card.kind], rarity: card.rarity,
    size: isFighter(card.kind) ? null : card.size ?? 1,
    description: card.description || "",
    image: card.image ? `${loaded.assets}${card.image}` : loaded.default_images[card.kind],
    weapon: card.kind === "weapon" ? filled(card) : null,
    character: isFighter(card.kind) ? { stats: filled(card.stats), slots: (card.slots || []).map(filled) } : null,
    passive: card.passive || null,
    restriction: loaded.restriction_names[availabilityOf(card, loaded.collection.rarities)],
  };
}

// --- new cards -------------------------------------------------------------------------------

function copyOf(card, cards) {
  const name = `${card.name} (copy)`;
  return { ...clone(card), name, id: slug(name, cards.map((c) => c.id)) };
}

function blank(kind, { cards = [], rarities = {}, weapon_types = [], action_types = [] }) {
  const base = {
    id: slug("New card", cards.map((c) => c.id)), name: "New card",
    rarity: Object.keys(rarities)[0] || "", weight: 1, description: "", image: null, kind,
  };
  if (isFighter(kind)) {
    return {
      // Players could do nothing with a boss, so it isn't in their packs unless somebody wants that.
      ...base, ...(kind === "boss" && { availability: "unobtainable" }), stats: { max_health: kind === "boss" ? 1000 : 100, accuracy: 80, crit_chance: 10, action_rate: 1 },
      slots: [{ id: "weapons", name: "Weapons", amount: 3, kinds: ["weapon"] }],
    };
  }
  if (kind !== "weapon") return { ...base, size: 1, rules: [] };
  return {
    ...base, size: 1, weapon_type: weapon_types[0] || "", action_type: action_types[0] || "",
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
