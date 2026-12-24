// Searching, filtering and sorting cards, shared by the inventory and the picker for a
// loadout. On the cards page the values live in the address (useQueryState with FILTERS).

import { html, Choice, SearchBox } from "/static/player.js";

export const FILTERS = { q: "", kind: "", rarity: "", weapon: "", size: "", sort: "" };
export const NO_FILTERS = { q: "", kind: "", rarity: "", weapon: "", size: "" };

const textOf = (card) =>
  [card.name, card.kind_name, card.weapon?.weapon_type, card.passive?.name, card.passive?.description, card.description]
    .filter(Boolean).join(" ").toLowerCase();

/** The cards that match, sorted. They come rarest first, which is the default order. */
export function filterCards(cards, { q, kind, rarity, weapon, size, sort }, owned) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const found = cards.filter((card) =>
    (!kind || card.kind === kind) && (!rarity || card.rarity === rarity)
    && (!weapon || card.weapon?.weapon_type === weapon) && (!size || String(card.size) === size)
    && words.every((word) => textOf(card).includes(word)));
  if (sort === "name") found.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === "copies") found.sort((a, b) => owned[b.id] - owned[a.id]);
  if (sort === "size") found.sort((a, b) => (a.size || 0) - (b.size || 0));
  return found;
}

const SORTS = [["", "Rarest first"], ["name", "By name"], ["copies", "Most copies first"], ["size", "Smallest first"]];

/** The controls. `cards` decides what there is to choose from: a filter that wouldn't tell
 * anything apart is left out. `also`: more { kind, kind_name, rarity } that can be shown.
 * `counted`: whether copies matter. */
export function CardFilters({ cards, also = [], rarities, counted = true, values, set, children }) {
  const all = [...cards, ...also];
  const kinds = [...new Map(all.map((c) => [c.kind, c.kind_name]))];
  const used = new Set(all.map((c) => c.rarity));
  const weapons = [...new Set(cards.map((c) => c.weapon?.weapon_type).filter(Boolean))].sort().map((w) => [w, w]);
  const sizes = [...new Set(cards.map((c) => c.size).filter((s) => s != null))].sort((a, b) => a - b)
    .map((s) => [String(s), `Size ${s}`]);
  const choice = (name, label, everything, options) => (options.length > 1 || values[name]) && html`
    <${Choice} label=${label} value=${values[name]} options=${[["", everything], ...options]}
      onChange=${(value) => set({ [name]: value })} />`;
  return html`
    <div class="row filters">
      <${SearchBox} value=${values.q} placeholder="Search cards" onSearch=${(q) => set({ q })} />
      ${choice("kind", "Kind", "All kinds", kinds)}
      ${choice("rarity", "Rarity", "All rarities", rarities.filter((r) => used.has(r.key)).reverse().map((r) => [r.key, r.name]))}
      ${choice("weapon", "Weapon type", "All weapon types", weapons)}
      ${choice("size", "Size", "All sizes", sizes)}
      <${Choice} label="Sort" value=${values.sort} options=${SORTS.filter(([sort]) => counted || sort !== "copies")} onChange=${(sort) => set({ sort })} />
      ${children}
      ${Object.keys(NO_FILTERS).some((name) => values[name]) && html`
        <button type="button" class="small ghost" onClick=${() => set(NO_FILTERS)}>Clear</button>`}
    </div>`;
}
