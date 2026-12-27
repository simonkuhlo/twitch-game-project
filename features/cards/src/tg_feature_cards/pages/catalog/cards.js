// The Cards tab of a collection: a list to search, filter and sort. Each card has its own page.

import { html, Choice, DataTable, SearchBox, useQueryState } from "/static/player.js";
import { availabilityOf } from "./availability.js";

const isFighter = (card) => card.kind === "character" || card.kind === "boss";

export function CardList({ base, loaded }) {
  const [{ q, kind, rarity, sort }, set] = useQueryState({ q: "", kind: "", rarity: "", sort: "name" });
  const { collection, kind_names: kinds, owned } = loaded;
  const rarities = collection.rarities || {};
  const ranks = Object.keys(rarities);
  const needle = q.trim().toLowerCase();
  const values = {
    name: (c) => c.name.toLowerCase(),
    kind: (c) => kinds[c.kind] || c.kind,
    rarity: (c) => ranks.indexOf(c.rarity),
    size: (c) => (isFighter(c) ? 0 : c.size ?? 1),
    owned: (c) => owned[c.id] || 0,
  };
  const down = sort.startsWith("-");
  const value = values[sort.replace("-", "")] || values.name;
  const order = (a, b) => (value(a) < value(b) ? -1 : value(a) > value(b) ? 1 : 0) * (down ? -1 : 1)
    || a.name.localeCompare(b.name);
  const all = collection.cards || [];
  const rows = all.filter((c) => (!kind || c.kind === kind) && (!rarity || c.rarity === rarity)
    && (!needle || `${c.name} ${c.id}`.toLowerCase().includes(needle))).sort(order);
  const columns = [
    { key: "name", title: "Name", cell: (c) => html`
      <span class="dot" style=${{ background: rarities[c.rarity]?.color || "var(--muted)" }}></span> <a href=${`${base}/cards/${c.id}`}>${c.name}</a>
      ${availabilityOf(c, rarities) !== "normal" && html` <span class="muted small">${loaded.restriction_names[availabilityOf(c, rarities)]}</span>`}` },
    { key: "kind", title: "Kind", cell: (c) => kinds[c.kind] || c.kind },
    { key: "rarity", title: "Rarity", cell: (c) => rarities[c.rarity]?.name || c.rarity },
    { key: "size", title: "Size", numeric: true, cell: (c) => (isFighter(c) ? "" : c.size ?? 1) },
    { key: "owned", title: "Owned", numeric: true, cell: (c) => owned[c.id] || 0 },
  ];
  return html`
    <section class="card">
      <div class="row">
        <${SearchBox} value=${q} placeholder="Search cards" onSearch=${(text) => set({ q: text })} />
        <${Choice} label="Kind" value=${kind} options=${[["", "All kinds"], ...Object.entries(kinds)]} onChange=${(v) => set({ kind: v })} />
        <${Choice} label="Rarity" value=${rarity} options=${[["", "All rarities"], ...ranks.map((key) => [key, rarities[key].name])]}
          onChange=${(v) => set({ rarity: v })} />
        <span class="muted">${rows.length === all.length ? `${all.length} cards` : `${rows.length} of ${all.length} cards`}</span>
      </div>
      <nav class="row tab-links" aria-label="New card">
        <span>New:</span>
        ${Object.entries(kinds).map(([key, name]) => html`<a href=${`${base}/new/${key}`}>${name}</a>`)}
      </nav>
      <${DataTable} columns=${columns} rows=${rows} sort=${sort} onSort=${(next) => set({ sort: next })}
        empty=${all.length ? "No card matches." : "No cards yet. Start with a character: nobody can play without one."} />
    </section>`;
}
