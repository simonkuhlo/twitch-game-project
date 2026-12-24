// The cards feature's Card catalog page in the admin area. Every collection, card and pack has an
// address of its own below `base`:
//
//   <base>                              the collections, new, import
//   <base>/<collection>/cards           its cards          .../cards/<card>    one card
//   <base>/<collection>/packs           its packs          .../packs/<pack>    one pack and its reward
//   <base>/<collection>/rarities        rarities and types
//   <base>/<collection>/details         credits, enable, export, remove
//   <base>/<collection>/new/<kind>      a new card, or "pack"; ?copy=<id> starts with a copy
//
// Each page saves on its own (collections/editing.py); changes apply when the system restarts.

import { html, useState, useEffect, api, navigate, pathBelow, useLocation, ActionButton, DataTable, loadStyles } from "/static/player.js";
import { CollectionPage } from "./catalog/collection.js";
import { API, ImportCollection, errorText } from "./catalog/sharing.js";
import { slug } from "./catalog/saving.js";

loadStyles("/f/cards/admin-tools.css");
loadStyles("/f/cards/card.css");

export function AdminPage({ base }) {
  const { path } = useLocation();
  const [id, ...parts] = pathBelow(path, base);
  const [message, setMessage] = useState("");
  if (!id) return html`<${Collections} base=${base} message=${message} setMessage=${setMessage} />`;
  const removed = (text) => { setMessage(text); navigate(base); };
  return html`<${CollectionPage} key=${id} id=${id} base=${`${base}/${id}`} home=${base} parts=${parts} onRemoved=${removed} />`;
}

function Collections({ base, message, setMessage }) {
  const [list, setList] = useState(null);
  const [error, setError] = useState("");
  const reload = () => api("GET", API).then((data) => { setList(data); setError(""); }).catch((e) => setError(errorText(e)));
  useEffect(() => { reload(); return () => setMessage(""); }, []);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!list) return html`<p class="muted">Loading…</p>`;
  const imported = async ({ replaced }, name) => {
    setMessage(`${name} was ${replaced ? `updated. The old folder is kept in ${replaced}.` : "installed."} Restart the system in the manager.`);
    await reload();
  };
  const columns = [
    { key: "name", title: "Name", cell: (c) => html`<a href=${`${base}/${c.id}/cards`}>${c.name}</a>` },
    { key: "author", title: "Author", cell: (c) => c.author },
    { key: "cards", title: "Cards", numeric: true, cell: (c) => (c.error ? "–" : c.cards) },
    { key: "packs", title: "Packs", numeric: true, cell: (c) => (c.error ? "–" : c.packs) },
    { key: "state", title: "State", cell: (c) => html`
      ${c.enabled ? "Enabled" : html`<span class="muted">Not enabled</span>`}
      ${c.error && html` · <span class="error" title=${c.error}>invalid</span>`}
      ${c.restart_needed && html` · <span class="notice">restart needed</span>`}` },
  ];
  return html`
    <section class="card">
      <h2>Collections</h2>
      ${!list.set_up && html`<p class="notice">Nobody can play yet: the game needs an enabled collection with at least
        one character. Create, import or enable a collection, then restart the system in the manager.</p>`}
      ${message && html`<p class="notice" role="status">${message}</p>`}
      <${DataTable} columns=${columns} rows=${list.collections} empty="There are no collections yet." />
      <${NewCollection} base=${base} />
      <${ImportCollection} onImported=${imported} />
    </section>`;
}

export function NewCollection({ base }) {
  const [typedId, setTypedId] = useState(null); // null: made from the name
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const id = typedId ?? (name.trim() ? slug(name) : "");
  const create = async () => {
    try {
      await api("POST", API, { id, name });
      navigate(`${base}/${id}/cards`);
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
          onInput=${(e) => setTypedId(e.target.value)} />
        <${ActionButton} action=${create} disabled=${!/^[a-z0-9_]+$/.test(id) || !name.trim()}>Create<//>
      </div>
      <p class="muted small">The id (a–z, 0–9, _) is part of every card's id and can't be changed later.</p>
      ${error && html`<p class="error">${error}</p>`}
    </details>`;
}
