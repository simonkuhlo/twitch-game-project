// What the editors of the Card catalog page share: a draft that asks before it is lost, saving
// one part of a collection, and showing why it was refused.

import { html, useState, useRef, api, useLeaveGuard, ActionButton } from "/static/player.js";
import { errorText } from "./sharing.js";

export const clone = (value) => JSON.parse(JSON.stringify(value));

/** An id made from a name: "Pax Trueshot" -> "pax_trueshot", not one of `taken`. */
export function slug(name, taken = []) {
  const plain = name.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/ß/g, "ss");
  let base = plain.replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "") || "new";
  if (/^\d+$/.test(base)) base = `n${base}`; // JavaScript would sort such keys to the front
  let id = base;
  for (let k = 2; taken.includes(id); k++) id = `${base}_${k}`;
  return id;
}

/** What is being edited. `what` names it in the question before it is lost. `generation` changes
 * with discard(): use it as a key for inputs that keep state. Call leave() when the draft is
 * done with, before going to another page. */
export function useDraft(initial, what) {
  const [draft, setDraft] = useState(() => clone(initial));
  const [generation, setGeneration] = useState(0);
  const changed = JSON.stringify(draft) !== JSON.stringify(initial);
  const dirty = useRef(false);
  const left = useRef(false);
  dirty.current = changed;
  useLeaveGuard(() => dirty.current && !left.current, () => `Discard the unsaved changes to ${what}?`);
  const discard = () => { setDraft(clone(initial)); setGeneration((n) => n + 1); };
  return { draft, setDraft, changed, discard, generation, leave: () => { left.current = true; } };
}

/** `[result, save, clear]`: save(method, url, body) keeps a refusal in `result` and returns
 * whether it was saved. */
export function useSave() {
  const [result, setResult] = useState(null);
  const save = async (method, url, body) => {
    let answer;
    try {
      answer = await api(method, url, body);
    } catch (e) {
      answer = { outcome: "invalid", message: errorText(e), problems: [] };
    }
    setResult(answer.outcome === "saved" ? null : answer);
    return answer.outcome === "saved";
  };
  return [result, save, () => setResult(null)];
}

/** Heading, state and buttons of an editor. `isNew`: can be saved as it is. */
export function EditorHead({ title, changed, isNew = false, onSave, onDiscard, saveLabel = "Save", disabled = false, children }) {
  return html`
    <div class="row">
      <h2 class="grow">${title}</h2>
      ${children}
      ${changed && html`<span class="muted">Unsaved changes</span>`}
      ${!isNew && html`<button class="ghost" disabled=${!changed} onClick=${onDiscard}>Discard</button>`}
      <${ActionButton} action=${onSave} disabled=${disabled || !(changed || isNew)}>${saveLabel}<//>
    </div>`;
}

const ONE_OF = { rules: "rule", effects: "effect", slots: "slot group" };
const SKIPPED = ["modify", "reset", "set_health", "heal", "damage", "set_targeting", "block"]; // which effect model was used

/** `["passive", "rules", 0, "effects", 1, "modify", "add"]` -> "passive, rule 1, effect 2, add". */
export function placeOf(path) {
  const words = [];
  path.forEach((part, i) => {
    const before = path[i - 1];
    if (typeof part === "number") words.push(`${ONE_OF[before] || before} ${part + 1}`);
    else if (typeof path[i + 1] === "number") return; // named together with the number
    else if (!(SKIPPED.includes(part) && typeof before === "number")) words.push(part.replaceAll("_", " "));
  });
  return words.join(", ");
}

/** Why it was not saved. `onReload`: for something changed by somebody else meanwhile. */
export function Refusal({ result, onReload, children }) {
  if (!result) return null;
  const problems = result.problems || [];
  return html`
    <div class="error" role="alert">
      <p>${result.message}</p>
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p.path.length > 0 && html`<b>${placeOf(p.path)}:</b> `}${p.message}</li>`)}</ul>`}
      ${result.outcome === "stale" && onReload && html`<${ActionButton} class="ghost" action=${onReload}>Discard mine and load it again<//>`}
      ${children}
    </div>`;
}
