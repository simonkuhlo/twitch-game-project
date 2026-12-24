// The Details tab of a collection: name and credits, and what concerns it as a whole.

import { html } from "/static/player.js";
import { CollectionActions } from "./sharing.js";
import { EditorHead, Refusal, useDraft, useSave } from "./saving.js";

const FIELDS = [
  ["name", "Name", ""],
  ["author", "Author", "Who made the cards and the art"],
  ["license", "License", "What others may do with it, e.g. CC BY 4.0"],
  ["version", "Version", "Any text, e.g. 1.2"],
];

export function Details({ loaded, reload, onSaved, onRemoved }) {
  const { collection } = loaded;
  const initial = Object.fromEntries(
    ["name", "author", "license", "version", "description"].map((key) => [key, collection[key] || ""]));
  const { draft, setDraft, changed, discard } = useDraft(initial, "the details");
  const [result, save, clear] = useSave();
  const text = (key) => (e) => setDraft({ ...draft, [key]: e.target.value });
  const submit = async () => {
    if (await save("PUT", `${loaded.url}/details`, { item: draft, version: loaded.versions.details })) await onSaved("Saved.");
  };
  return html`
    <section class="card">
      <${EditorHead} title="Details" changed=${changed} onSave=${submit} onDiscard=${() => { discard(); clear(); }} />
      <${Refusal} result=${result} onReload=${async () => { discard(); clear(); await reload(); }} />
      <div class="fields">
        ${FIELDS.map(([key, label, hint]) => html`
          <label>${label}</label>
          <input aria-label=${label} value=${draft[key]} placeholder=${hint} onInput=${text(key)} />`)}
        <label>Description</label>
        <textarea aria-label="Description" rows="3" value=${draft.description} onInput=${text("description")}></textarea>
      </div>
    </section>
    <section class="card">
      <h2>The whole collection</h2>
      <${CollectionActions} loaded=${loaded} changed=${changed} reload=${reload} onRemoved=${onRemoved} />
      <p class="muted">Stored in <code>${loaded.folder}</code></p>
    </section>`;
}
