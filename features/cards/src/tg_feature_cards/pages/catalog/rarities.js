// The Rarities & types tab of a collection: what its cards and packs refer to. Keys are fixed once
// saved, since cards, packs and rules name them.

import { html, useState, Choice } from "/static/player.js";
import { AVAILABILITY } from "./availability.js";
import { EditorHead, Refusal, slug, useDraft, useSave } from "./saving.js";

const NEW_RARITY_COLOR = "#888888"; // look-ok: saved in the collection, for the streamer to change

export function Lists({ loaded, reload, onSaved }) {
  const { collection } = loaded;
  const cards = collection.cards || [];
  const saved = Object.keys(collection.rarities || {});
  const { draft, setDraft, changed, discard } = useDraft({
    rarities: Object.entries(collection.rarities || {}).map(([key, rarity]) => ({ key, ...rarity })),
    weapon_types: collection.weapon_types || [],
    fire_modes: collection.fire_modes || [],
  }, "the rarities and types");
  const [result, save, clear] = useSave();
  const submit = async () => {
    const item = { ...draft, rarities: Object.fromEntries(draft.rarities.map(({ key, ...rarity }) => [key, rarity])) };
    if (await save("PUT", `${loaded.url}/rarities`, { item, version: loaded.versions.rarities })) await onSaved("Saved.");
  };
  const set = (rarities) => setDraft({ ...draft, rarities });
  const change = (index, values) => set(draft.rarities.map((r, i) => (i === index ? { ...r, ...values } : r)));
  const rename = (index, name) => {
    const { key } = draft.rarities[index];
    const others = draft.rarities.filter((_, i) => i !== index).map((r) => r.key);
    change(index, saved.includes(key) ? { name } : { name, key: slug(name, [...others, ...saved]) });
  };
  const moveUp = (index) => {
    const next = [...draft.rarities];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    set(next);
  };
  const add = () => set([...draft.rarities, {
    key: slug("New rarity", [...saved, ...draft.rarities.map((r) => r.key)]), name: "New rarity", color: NEW_RARITY_COLOR,
  }]);
  const used = (field, value) => cards.filter((card) => card[field] === value).length;
  return html`
    <section class="card">
      <${EditorHead} title="Rarities & types" changed=${changed} onSave=${submit} onDiscard=${() => { discard(); clear(); }} />
      <${Refusal} result=${result} onReload=${async () => { discard(); clear(); await reload(); }} />
      <h3>Rarities, from most common to rarest</h3>
      <table class="compact">
        <thead><tr><th>Name</th><th>Color</th><th>Players can</th><th>Key</th><th class="num">Cards</th><th></th></tr></thead>
        <tbody>
          ${draft.rarities.map((rarity, i) => html`
            <tr key=${i}>
              <td><input aria-label=${`Name of rarity ${i + 1}`} value=${rarity.name} onInput=${(e) => rename(i, e.target.value)} /></td>
              <td><input type="color" aria-label=${`Color of ${rarity.name}`} value=${rarity.color} onInput=${(e) => change(i, { color: e.target.value })} /></td>
              <td><${Choice} label=${`What players can do with ${rarity.name} cards`} value=${rarity.availability || "normal"} options=${AVAILABILITY}
                onChange=${(availability) => change(i, { availability })} /></td>
              <td><code>${rarity.key}</code></td>
              <td class="num">${used("rarity", rarity.key)}</td>
              <td class="num">
                <button class="small ghost" title=${`Move ${rarity.name} up`} disabled=${i === 0} onClick=${() => moveUp(i)}>↑</button>
                ${" "}<button class="small ghost" title=${`Remove ${rarity.name}`} onClick=${() => set(draft.rarities.filter((_, k) => k !== i))}>×</button>
              </td>
            </tr>`)}
        </tbody>
      </table>
      <div class="row"><button class="ghost" onClick=${add}>Add a rarity</button></div>
      <p class="muted small">Trophies can't be equipped or played, and unobtainable cards never reach a player. Bosses and their
        allies can have all of them. A single card can differ from its rarity.</p>
      <${Types} title="Weapon types" hint="e.g. rifle" values=${draft.weapon_types} used=${(type) => used("weapon_type", type)}
        onChange=${(weapon_types) => setDraft({ ...draft, weapon_types })} />
      <${Types} title="Fire modes" hint="e.g. single" values=${draft.fire_modes} used=${(type) => used("fire_mode", type)}
        onChange=${(fire_modes) => setDraft({ ...draft, fire_modes })} />
      <p class="muted small">Weapons have one type of each. Rules and effects can be limited to them.</p>
    </section>`;
}

function Types({ title, hint, values, used, onChange }) {
  const [text, setText] = useState("");
  const value = text.trim();
  const add = (e) => { e.preventDefault(); onChange([...values, value]); setText(""); };
  return html`
    <h3>${title}</h3>
    <div class="chips">
      ${values.map((type) => html`
        <span class="chip" key=${type}>${type} <span class="muted">${used(type)}</span>
          <button class="ghost" title=${`Remove ${type}`} onClick=${() => onChange(values.filter((v) => v !== type))}>×</button>
        </span>`)}
    </div>
    <form class="row" onSubmit=${add}>
      <input aria-label=${`New: ${title}`} placeholder=${hint} value=${text} onInput=${(e) => setText(e.target.value)} />
      <button class="ghost" disabled=${!value || values.includes(value)}>Add</button>
    </form>`;
}
