// Shared loadout builder pieces: pick a character and cards for it, or import a player's
// active loadout. Used by the Balancing and Simulators admin pages.

import { html, useState, useEffect, api, ActionButton } from "/static/player.js";

export function ContenderEditor({ contender, catalog, onChange, onRandomize, onCopy, onRemove }) {
  const cards = Object.fromEntries(catalog.cards.map((c) => [c.id, c]));
  const character = catalog.characters.find((c) => c.id === contender.character) || catalog.characters[0];
  const room = character.slots.reduce((sum, s) => sum + s.amount, 0);
  const used = contender.cards.reduce((sum, id) => sum + (cards[id]?.size || 1), 0);
  return html`
    <div class="contender">
      <div class="row">
        <input value=${contender.name} onInput=${(e) => onChange({ name: e.target.value })} />
        <select value=${character.id} onChange=${(e) => onChange({ character: e.target.value })}>
          ${catalog.characters.map((c) => html`<option value=${c.id}>${c.name}</option>`)}
        </select>
      </div>
      <div class="chips">
        ${contender.cards.length === 0 && html`<span class="muted">No cards</span>`}
        ${contender.cards.map((id, i) => html`
          <span class="chip" style=${{ borderColor: cards[id]?.color || "#888" }}>
            ${cards[id]?.name || id}
            <button class="small ghost" onClick=${() => onChange({ cards: contender.cards.filter((_, j) => j !== i) })}>x</button>
          </span>`)}
      </div>
      <div class="row">
        <select value="" onChange=${(e) => { const id = e.target.value; e.target.value = ""; if (id) onChange({ cards: [...contender.cards, id] }); }}>
          <option value="">Add card...</option>
          ${catalog.cards.map((c) => html`<option value=${c.id}>${c.name} (${c.rarity} ${c.kind_name})</option>`)}
        </select>
        <span class=${used > room ? "error small" : "muted small"}>${used}/${room} slots</span>
        <span class="grow"></span>
        ${onRandomize && html`<${ActionButton} class="small ghost" title="Another character with other cards" action=${onRandomize}>Randomize<//>`}
        ${onCopy && html`<button class="small ghost" onClick=${onCopy}>Copy</button>`}
        ${onRemove && html`<button class="small ghost" onClick=${onRemove}>Remove</button>`}
      </div>
    </div>`;
}

// Adds a player's active character with its current loadout.
export function PlayerImport({ onImport, label = "Add a player's loadout..." }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState([]);
  useEffect(() => {
    if (!query.trim()) { setFound([]); return undefined; }
    const timer = setTimeout(() => {
      api("GET", `/api/admin/players?q=${encodeURIComponent(query.trim())}&limit=8`).then((list) => setFound(list.players)).catch(() => setFound([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  const pick = async (player) => {
    const data = await api("GET", `/f/cards/api/admin/players/${encodeURIComponent(player.id)}`);
    const character = data.characters.find((c) => c.id === data.active_character);
    onImport({ name: player.display_name, character: character.id, cards: Object.values(character.loadout).flat() });
    setQuery("");
  };
  return html`
    <span class="player-import">
      <input type="search" placeholder=${label} value=${query} onInput=${(e) => setQuery(e.target.value)} />
      ${found.length > 0 && html`
        <span class="found">
          ${found.map((p) => html`<${ActionButton} class="small ghost" action=${() => pick(p)}>${p.display_name}<//>`)}
        </span>`}
    </span>`;
}
