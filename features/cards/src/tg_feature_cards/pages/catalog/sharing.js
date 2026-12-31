// Parts of the Card catalog page that deal with whole collections and files: enable, disable,
// export and remove a collection, import one from a file, choose or upload an image.
// The API is in api.py and sharing_api.py of collections/.

import { html, useState, api, ActionButton } from "/static/player.js";

export const API = "/f/cards/api/admin/collections";
const IMPORT = "/f/cards/api/admin/import";

export const errorText = (e) => (Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d).join(" ") : e.message);

const copies = (n) => `${n} ${n === 1 ? "copy" : "copies"}`;

function consequences({ owned, used_by, needed }) {
  return [
    owned > 0 && `Players own ${copies(owned)} of its cards. They are kept, but can't be used until the collection is back.`,
    used_by.length > 0 && `It is used by ${used_by.join(", ")}. Redeemed packs of it are refunded.`,
    needed && "No other enabled collection has a character: nobody can play without this one.",
  ].filter(Boolean).map((line) => `\n\n${line}`).join("");
}

// --- one collection: enable, disable, export, remove -------------------------------------

export function CollectionActions({ loaded, changed, reload, onRemoved }) {
  const [error, setError] = useState("");
  const [missing, setMissing] = useState(null); // what the exported file would lack
  const failed = (e) => setError(errorText(e));
  const name = loaded.collection.name || loaded.id;
  const url = `${API}/${loaded.id}`;
  const enable = async () => {
    setError("");
    await api("PUT", `${url}/enabled`, { enabled: !loaded.enabled });
    await reload();
  };
  const check = async () => {
    setError("");
    const { warnings } = await api("GET", `${url}/export/check`);
    setMissing(warnings);
    if (!warnings.length) window.location.assign(`${url}/export`); // a download, the page stays
  };
  const remove = async () => {
    setError("");
    const { folder } = await api("DELETE", url);
    await onRemoved(`${name} was removed. Its folder is kept in ${folder}. Restart the system in the manager.`);
  };
  return html`
    <div class="row collections">
      <${ActionButton} class="ghost" action=${enable} onError=${failed}
        confirm=${loaded.enabled ? `Disable ${name}?${consequences(loaded.usage)}` : null}>
        ${loaded.enabled ? "Disable" : "Enable"}<//>
      <${ActionButton} class="ghost" action=${check} onError=${failed} disabled=${changed}
        title=${changed ? "Save or discard your changes first" : "Download as one file to pass on"}>Export<//>
      <${ActionButton} class="danger" action=${remove} onError=${failed} disabled=${changed}
        confirm=${`Remove ${name}?${consequences(loaded.usage)}\n\nIts folder is moved to the removed collections, not deleted.`}>
        Remove collection<//>
    </div>
    ${error && html`<p class="error">${error}</p>`}
    ${missing?.length > 0 && html`
      <div class="notice">
        <p>The file will work, but:</p>
        <ul>${missing.map((text) => html`<li>${text}</li>`)}</ul>
        <a href=${`${url}/export`} download onClick=${() => setMissing(null)}>Download anyway</a>
      </div>`}`;
}

// --- import ------------------------------------------------------------------------------

export function ImportCollection({ onImported, open = false }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState("");
  const failed = (e) => setError(errorText(e));
  const look = async (chosen, id = "") => {
    setError("");
    try {
      setPreview(await api("POST", `${IMPORT}/preview?${new URLSearchParams({ id })}`, chosen));
      setFile(chosen);
    } catch (e) {
      failed(e);
    }
  };
  const close = () => { setFile(null); setPreview(null); setError(""); };
  const install = async (enable) => {
    setError("");
    const query = new URLSearchParams({ id: preview.id, expected: preview.version, enable });
    const done = await api("POST", `${IMPORT}?${query}`, file);
    close();
    await onImported(done, preview.name);
  };
  return html`
    <details class="new-collection" open=${open || preview !== null || undefined}>
      <summary>Import a collection</summary>
      <div class="row">
        <input type="file" accept=".zip" aria-label="Collection file" onChange=${async (e) => {
          const [chosen] = e.target.files;
          e.target.value = ""; // so the same file can be chosen again
          setPreview(null);
          if (chosen) await look(chosen);
        }} />
      </div>
      <p class="muted small">A file someone exported here. You see what is in it before anything is installed.</p>
      ${error && html`<p class="error">${error}</p>`}
      ${preview && html`<${Preview} key=${`${preview.id}:${preview.version}`} preview=${preview} install=${install}
        failed=${failed} look=${(id) => look(file, id)} close=${close} />`}
    </details>`;
}

function Preview({ preview, install, failed, look, close }) {
  const [id, setId] = useState(preview.exists ? `${preview.id}_2` : preview.id);
  const [enable, setEnable] = useState(true);
  const blocked = preview.problems.length > 0;
  const counts = Object.entries(preview.cards).map(([kind, n]) => `${n} × ${kind}`).join(", ");
  const { changes } = preview;
  const lost = changes?.removed.reduce((sum, card) => sum + card.owned, 0) || 0;
  return html`
    <section class="import-preview" aria-label="Import preview">
      <h3>${preview.name} ${preview.collection_version && html`<span class="muted small">${preview.collection_version}</span>`}</h3>
      ${preview.description && html`<p>${preview.description}</p>`}
      <p class="muted">By ${preview.author || "someone unnamed"} · License: ${preview.license || "not stated"}</p>
      <p>${counts || "No cards"} · Packs: ${preview.packs.join(", ") || "none"} · ${preview.image_count} images</p>
      <div class="row collections">
        ${preview.images.map((image) => html`<img class="preview" key=${image.path} src=${image.url} alt=${image.path} title=${image.path} />`)}
        ${preview.image_count > preview.images.length && html`<span class="muted">and ${preview.image_count - preview.images.length} more</span>`}
      </div>
      ${preview.warnings.length > 0 && html`<ul class="notice">${preview.warnings.map((text) => html`<li>${text}</li>`)}</ul>`}
      ${blocked && html`<ul class="error">${preview.problems.map((text) => html`<li>${text}</li>`)}</ul>`}
      ${preview.exists && html`
        <p class="notice">You already have a collection <code>${preview.id}</code>. Updating replaces it, with everything you
          changed in it. The old folder is kept.</p>
        ${changes
          ? html`
            <${Changed} title="New" cards=${changes.added} />
            <${Changed} title="Changed" cards=${changes.changed} />
            <${Changed} title="Removed" cards=${changes.removed} />
            ${!changes.added.length && !changes.changed.length && !changes.removed.length && html`<p>The cards are the same.</p>`}
            ${lost > 0 && html`<p class="error">Players own ${copies(lost)} of removed cards. They are kept, but can't be used.</p>`}`
          : html`<p>The one you have is invalid, so the differences can't be shown.</p>`}`}
      <div class="row collections">
        ${!preview.exists && html`<label><input type="checkbox" checked=${enable} onChange=${(e) => setEnable(e.target.checked)} /> Enable it</label>`}
        <${ActionButton} action=${() => install(enable)} onError=${failed} disabled=${blocked}>
          ${preview.exists ? `Update ${preview.id}` : `Install as ${preview.id}`}<//>
        <button class="ghost" onClick=${close}>Cancel</button>
      </div>
      <div class="row collections">
        <input aria-label="Other id" pattern="[a-z0-9_]+" value=${id} onInput=${(e) => setId(e.target.value)} />
        <${ActionButton} class="ghost" action=${() => look(id)} disabled=${!/^[a-z0-9_]+$/.test(id) || id === preview.id}>
          Use this id instead<//>
      </div>
    </section>`;
}

function Changed({ title, cards }) {
  if (!cards.length) return null;
  return html`<p><b>${title}:</b> ${cards.map((c) => (c.owned ? `${c.name} (${copies(c.owned)} owned)` : c.name)).join(", ")}</p>`;
}

// --- images ------------------------------------------------------------------------------

// Choose one of the collection's images or upload another. `images` and `setImages`: the
// paths there are; `label` names what the image is for, `none` what there is without one.
export function ImageField({ value, onChange, loaded, images, setImages, label, none = "Default image" }) {
  const [error, setError] = useState("");
  const upload = async (e) => {
    const [file] = e.target.files;
    e.target.value = "";
    if (!file) return;
    setError("");
    try {
      const added = await api("POST", `${API}/${loaded.id}/images?${new URLSearchParams({ name: file.name })}`, file);
      setImages(added.images);
      onChange(added.image);
    } catch (problem) {
      setError(errorText(problem));
    }
  };
  const missing = value && !images.includes(value);
  return html`
    <span class="row collections">
      <select class="grow" aria-label=${label} value=${value || ""} onChange=${(e) => onChange(e.target.value || null)}>
        <option value="">${none}</option>
        ${missing && html`<option value=${value}>${value}</option>`}
        ${images.map((path) => html`<option key=${path} value=${path}>${path}</option>`)}
      </select>
      <input type="file" accept=${loaded.image_types.join(",")} aria-label=${`Upload: ${label}`} onChange=${upload} />
      ${value && html`<img class="preview" src=${`${loaded.assets}${value}`} alt="" />`}
      ${error && html`<span class="error small">${error}</span>`}
    </span>`;
}
