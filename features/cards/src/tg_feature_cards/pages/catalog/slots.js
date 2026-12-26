// A character's slot groups as a table. Ids are made from the name and stay once saved, since
// players' loadouts refer to them.

import { html } from "/static/player.js";
import { NumberField } from "../fields.js";
import { slug } from "./saving.js";

const EQUIPABLE = ["weapon", "action", "passive", "consumable"];

export function SlotTable({ slots, saved, kinds, onChange }) {
  const change = (index, values) => onChange(slots.map((s, i) => (i === index ? { ...s, ...values } : s)));
  const rename = (index, name) => {
    const { id } = slots[index];
    const taken = [...saved, ...slots.filter((_, i) => i !== index)].map((s) => s.id);
    change(index, saved.some((s) => s.id === id) ? { name } : { name, id: slug(name, taken) });
  };
  const toggle = (index, kind, on) => {
    const now = slots[index].kinds || [];
    change(index, { kinds: EQUIPABLE.filter((k) => (k === kind ? on : now.includes(k))) });
  };
  const moveUp = (index) => {
    const next = [...slots];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    onChange(next);
  };
  const add = () => onChange([...slots, { id: slug("New slots", [...saved, ...slots].map((s) => s.id)), name: "New slots", amount: 1, kinds: [] }]);
  return html`
    <table class="compact">
      <thead><tr><th>Name</th><th>Slots</th><th>Accepts</th><th></th></tr></thead>
      <tbody>
        ${slots.map((slot, i) => html`
          <tr key=${i}>
            <td><input aria-label=${`Name of slot group ${i + 1}`} title=${`Id: ${slot.id}`} value=${slot.name} onInput=${(e) => rename(i, e.target.value)} /></td>
            <td><${NumberField} class="count" aria-label=${`Slots of ${slot.name}`} min="1" step="1" value=${slot.amount} onChange=${(amount) => change(i, { amount })} /></td>
            <td><span class="checks">
              ${EQUIPABLE.map((kind) => html`
                <label><input type="checkbox" aria-label=${`${slot.name} accepts ${kinds[kind]}`} checked=${(slot.kinds || []).includes(kind)}
                  onChange=${(e) => toggle(i, kind, e.target.checked)} /> ${kinds[kind]}</label>`)}
              ${!(slot.kinds || []).length && html`<span class="muted small">none ticked: any of them</span>`}
            </span></td>
            <td class="num">
              <button class="small ghost" title=${`Move ${slot.name} up`} disabled=${i === 0} onClick=${() => moveUp(i)}>↑</button>
              ${" "}<button class="small ghost" title=${`Remove ${slot.name}`} disabled=${slots.length === 1} onClick=${() => onChange(slots.filter((_, k) => k !== i))}>×</button>
            </td>
          </tr>`)}
      </tbody>
    </table>
    <div class="row">
      <button class="ghost" onClick=${add}>Add slots</button>
      <span class="muted small">New cards are equipped into the first group that fits.</span>
    </div>`;
}
