// One collection of the Card catalog page: its state and tabs above, one of its pages below.

import { html, useState, useEffect, api } from "/static/player.js";
import { CardEditor } from "./card-editor.js";
import { CardList } from "./cards.js";
import { Details } from "./details.js";
import { PackEditor, PackList } from "./packs.js";
import { Lists } from "./rarities.js";
import { API, errorText } from "./sharing.js";

const TABS = [["cards", "Cards"], ["packs", "Packs"], ["rarities", "Rarities & types"], ["details", "Details"]];

export function CollectionPage({ id, base, home, parts, onRemoved }) {
  const [loaded, setLoaded] = useState(null);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(null); // { text, path }: shown on that page only
  const reload = () => api("GET", `${API}/${id}`)
    .then((data) => { setLoaded(data); setError(""); })
    .catch((e) => setError(errorText(e)));
  useEffect(() => { reload(); }, []);
  const crumbs = html`<nav class="breadcrumbs" aria-label="Breadcrumbs"><a href=${home}>Collections</a> › ${loaded?.collection.name || id}</nav>`;
  if (error) return html`${crumbs}<section class="card"><p class="error">${error}</p></section>`;
  if (!loaded) return html`${crumbs}<p class="muted">Loading…</p>`;

  const [section = "cards", item] = parts;
  const tab = section === "new" ? (item === "pack" ? "packs" : "cards") : section;
  const shared = {
    base,
    loaded: { ...loaded, url: `${API}/${id}` },
    setImages: (images) => setLoaded((now) => ({ ...now, images })),
    reload,
    onSaved: async (text) => { await reload(); setSaved({ text, path: location.pathname }); },
  };
  const page = () => {
    if (section === "new") {
      if (item === "pack") return html`<${PackEditor} key="new" ...${shared} />`;
      if (item in loaded.kind_names) return html`<${CardEditor} key=${`new ${item}`} kind=${item} ...${shared} />`;
    }
    if (section === "cards") return item ? html`<${CardEditor} key=${item} id=${item} ...${shared} />` : html`<${CardList} ...${shared} />`;
    if (section === "packs") return item ? html`<${PackEditor} key=${item} id=${item} ...${shared} />` : html`<${PackList} ...${shared} />`;
    if (section === "rarities") return html`<${Lists} key=${loaded.versions.rarities} ...${shared} />`;
    if (section === "details") return html`<${Details} key=${loaded.versions.details} onRemoved=${onRemoved} ...${shared} />`;
    return html`<section class="card"><p class="muted">There is no such page.</p></section>`;
  };
  return html`
    ${crumbs}
    <section class="card">
      <h2>${loaded.collection.name || id}</h2>
      <nav class="tab-links" aria-label="Collection">
        ${TABS.map(([key, title]) => html`
          <a href=${`${base}/${key}`} aria-current=${key === tab ? "page" : undefined}>${title}</a>`)}
      </nav>
      ${loaded.error && html`<p class="error">The saved collection is invalid right now: ${loaded.error}</p>`}
      ${saved?.path === location.pathname && html`<p class="notice" role="status">${saved.text}</p>`}
      ${loaded.restart_needed && html`<p class="notice">${loaded.enabled ? "Saved changes aren't running yet" : "Still running until the next restart"}: restart the system in the manager.</p>`}
      ${!loaded.enabled && html`<p class="notice">Not enabled: its cards and packs aren't part of the game. Enable it under Details.</p>`}
    </section>
    ${page()}`;
}
