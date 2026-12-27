// The Inventory tab: every card the viewer owns, and how many there are still to find. The
// server tells only kind and rarity of missing cards. Search and filters are in the address.

import { html, useMemo, useState, Choice, useQueryState } from "/static/player.js";
import { Card } from "../card.js";
import { CardDialog } from "./details.js";
import { CardFilters, FILTERS, NO_FILTERS, filterCards } from "./filters.js";

const SHOW = [["", "All cards"], ["owned", "Owned"], ["missing", "Missing"]];

export function Inventory({ data }) {
  const [values, set] = useQueryState({ ...FILTERS, show: "" });
  const [open, setOpen] = useState(null);
  const rarities = useMemo(() => Object.fromEntries(data.rarities.map((r) => [r.key, r])), [data]);
  const total = data.cards.length + data.missing.reduce((sum, m) => sum + m.count, 0);

  const cards = values.show === "missing" ? [] : filterCards(data.cards, values, data.owned);
  // Nothing else is known about missing cards, so other filters can't match them.
  const missing = values.show === "owned" || values.q.trim() || values.weapon || values.size ? []
    : data.missing.filter((m) => (!values.kind || m.kind === values.kind) && (!values.rarity || m.rarity === values.rarity));

  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">Inventory</h2>
        <span class="muted">${data.cards.length} of ${total} cards found</span>
      </div>
      <${CardFilters} cards=${data.cards} also=${data.missing} rarities=${data.rarities} values=${values} set=${set}>
        <${Choice} label="Show" value=${values.show} options=${SHOW} onChange=${(show) => set({ show })} />
      <//>
      ${data.cards.length === 0 && html`<p class="muted">No cards yet. Open a pack on stream!</p>`}
      ${data.cards.length > 0 && cards.length + missing.length === 0 && html`
        <p class="muted">No card matches. <button type="button" class="small ghost"
          onClick=${() => set({ ...NO_FILTERS, show: "" })}>Show all</button></p>`}
      <div class="tiles">
        ${cards.map((card) => html`
          <button type="button" class="tile" key=${card.id} onClick=${() => setOpen(card)}>
            <${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />
            <span class="tile-note">
              ${data.owned[card.id] > 1 && html`<span class="count">×${data.owned[card.id]}</span>`}
              ${card.id === data.active_character && html`<span class="badge">Active</span>`}
            </span>
          </button>`)}
        ${missing.flatMap((group) => Array.from({ length: group.count }, (_, i) => html`
          <${Silhouette} key=${`${group.kind} ${group.rarity} ${i}`} group=${group} rarity=${rarities[group.rarity]} />`))}
      </div>
    </section>
    ${open && html`
      <${CardDialog} key=${open.id} card=${open} data=${data} onClose=${() => setOpen(null)}>
        <${UsedBy} card=${open} data=${data} />
      <//>`}`;
}

function Silhouette({ group, rarity }) {
  return html`
    <div class="tile">
      <div class="card-face compact silhouette" style=${`--rarity: ${rarity?.color || "var(--muted)"}`}>
        <div class="card-image" aria-hidden="true">?</div>
        <div class="card-name">${group.kind_name}</div>
      </div>
      <span class="tile-note muted small">${rarity?.name || group.rarity}</span>
    </div>`;
}

// Which characters have the card equipped, with a way there.
function UsedBy({ card, data }) {
  if (card.restriction) return html`<p class="muted small">To keep, not to fight with</p>`;
  if (card.kind === "character") {
    return html`<a href=${`/f/cards/loadout/${encodeURIComponent(card.id)}`}>${card.name}'s loadout</a>`;
  }
  const users = data.characters.filter((c) => Object.values(data.loadouts[c.id]).some((ids) => ids.includes(card.id)));
  if (users.length === 0) return html`<p class="muted small">Not equipped</p>`;
  return html`
    <p class="small">Equipped by ${users.map((c, i) => html`${i > 0 && ", "}<a href=${`/f/cards/loadout/${encodeURIComponent(c.id)}`}>${c.name}</a>`)}</p>`;
}
