// Editing a loadout: its slot groups and a picker with the cards for one of them. Used by the
// Loadout tab (tabs/loadout.js) and for the fighters of the admin tools (contenders.js).
//
// Cards are equipped with a click, or by drag and drop (drag.js); both follow the same rules
// (loadout.js). The look is in slots.css.

import { html } from "/static/player.js";
import { useDrag } from "./drag.js";
import { accepts, applyDrop, canDropInto, cellsOf, freeCopies, placement, usedIn } from "./loadout.js";
import { Card, MissingCard } from "./card.js";
import { CardFilters, filterCards } from "./tabs/filters.js";

const INVENTORY = { inventory: true };

// What the parts below need to change `draft`: the drag and drop, `drop` for the buttons, and
// how a drop target looks. `root`: see useDrag.
export function useLoadoutDrag(rules, draft, setDraft, root) {
  const drop = (source, target) => {
    const next = applyDrop(rules, draft, source, target);
    if (next) setDraft(next);
  };
  const { drag, draggable } = useDrag(drop, root);
  // How a drop target looks while something is dragged over it.
  const dropClass = (target) => {
    if (!drag || JSON.stringify(drag.over) !== JSON.stringify(target)) return "";
    return applyDrop(rules, draft, drag.source, target) ? "drop-ok" : "drop-no";
  };
  return { drag, draggable, drop, dropClass };
}

// The dragged card, under the pointer.
export function DragGhost({ drag, cards, rarities }) {
  const card = drag && cards[drag.source.cardId];
  return card && html`
    <div class="drag-ghost" style=${`left: ${drag.x}px; top: ${drag.y}px`}>
      <${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />
    </div>`;
}

// A slot group: its heading selects it, and so does a click on one of its slots. Without
// `showDetails` the cards have no button for them.
export function SlotRow({ group, selected, onSelect, rules, draft, cards, rarities, drag, draggable, dropClass, drop, showDetails }) {
  const open = drag && canDropInto(rules, draft, drag.source, group);
  const count = (draft[group.id] || []).length;
  return html`
    <div class=${`group ${selected ? "selected" : ""} ${open ? "can-drop" : ""}`} role="group" aria-label=${group.name}
      style=${`--slots: ${group.amount}`} onClick=${(e) => { if (!e.target.closest("button")) onSelect(); }}>
      <button type="button" class="group-head" aria-pressed=${selected} onClick=${onSelect}>
        <b>${group.name}</b>
        <span class="muted">${usedIn(rules, draft, group)} / ${group.amount}</span>
      </button>
      <div class="cells">
        ${cellsOf(rules, draft, group).map((cell, position) => {
          // `cell` only tells the empty cells apart, for the highlight; the drop ignores it.
          const target = { group: group.id, index: cell.index, cell: position };
          if (cell.cardId === null) {
            return html`<div class=${`cell empty-slot ${dropClass(target)}`} data-drop=${JSON.stringify(target)}>empty</div>`;
          }
          const card = cards[cell.cardId];
          const name = card?.name || cell.cardId;
          const source = { cardId: cell.cardId, group: group.id, index: cell.index };
          const dragged = drag?.source.group === group.id && drag.source.index === cell.index;
          const move = (by) => drop(source, { group: group.id, index: cell.index + by });
          return html`
            <div class=${`cell ${dropClass(target)} ${dragged ? "drag-source" : ""}`} style=${`grid-column: span ${cell.span}`}
              data-drop=${JSON.stringify(target)} ...${draggable(source)}>
              ${card ? html`<${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />`
                : html`<${MissingCard} id=${cell.cardId} />`}
              <div class="cell-buttons">
                ${count > 1 && html`<button type="button" class="ghost" title=${`Move ${name} forward`} aria-label=${`Move ${name} forward`}
                  disabled=${cell.index === 0} onClick=${() => move(-1)}>‹</button>`}
                ${card && showDetails && html`<button type="button" class="ghost" title=${`Details of ${name}`} aria-label=${`Details of ${name}`}
                  onClick=${() => showDetails(card)}>i</button>`}
                <button type="button" class="ghost remove" title=${`Remove ${name}`} aria-label=${`Remove ${name}`}
                  onClick=${() => drop(source, INVENTORY)}>×</button>
                ${count > 1 && html`<button type="button" class="ghost" title=${`Move ${name} back`} aria-label=${`Move ${name} back`}
                  disabled=${cell.index === count - 1} onClick=${() => move(1)}>›</button>`}
              </div>
            </div>`;
        })}
      </div>
    </div>`;
}

// The cards that can go into the group: first those that fit now, then the others with the reason.
// `data` has the `cards` to choose from, the `rarities` and, if copies count, the `owned` ones;
// `empty` is said if no card is for this group. `values` and `set`: see tabs/filters.js.
export function Picker({ group, data, empty, onClose, values, set, rules, draft, cards, rarities, drag, draggable, dropClass, drop, showDetails }) {
  const suitable = data.cards.filter((card) => accepts(group, card));
  const found = filterCards(suitable, values, data.owned).map((card) => ({ card, ...placement(rules, draft, card.id, group) }));
  const fits = found.filter((entry) => entry.reason === null);
  const others = found.filter((entry) => entry.reason !== null);
  const end = { group: group.id, index: null };
  const removing = drag?.source.group != null;

  const tile = ({ card, source, free, reason, replace }) => {
    const movable = reason !== null && !free && applyDrop(rules, draft, source, end) !== null;
    const left = freeCopies(rules, draft, card.id);
    return html`
      <div class=${`tile ${reason ? "unavailable" : ""}`} key=${card.id} role="group" aria-label=${card.name}
        ...${free ? draggable({ cardId: card.id }) : {}}>
        <div class="tile-face" onClick=${() => { if (!reason) drop(source, end); }}>
          <${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />
        </div>
        <span class="tile-note small">
          ${reason || html`${card.size > 1 && `Size ${card.size}`}
            ${data.owned?.[card.id] > 1 && html`<span class="muted">${left} of ${data.owned[card.id]} free</span>`}`}
        </span>
        <div class="tile-buttons">
          ${!reason && html`<button type="button" class="small" onClick=${() => drop(source, end)}>Equip</button>`}
          ${movable && html`<button type="button" class="small" onClick=${() => drop(source, end)}>Move here</button>`}
          ${replace.length > 0 && html`
            <select aria-label=${`Replace with ${card.name}`} value="" onChange=${(e) => {
              const index = Number(e.target.value);
              e.target.value = "";
              drop(source, { group: group.id, index });
            }}>
              <option value="">${free ? "Replace…" : "Swap with…"}</option>
              ${replace.map((index) => html`
                <option value=${index}>${cards[draft[group.id][index]]?.name || draft[group.id][index]}</option>`)}
            </select>`}
          <button type="button" class="small ghost" aria-label=${`Details of ${card.name}`} onClick=${() => showDetails(card)}>Details</button>
        </div>
      </div>`;
  };

  return html`
    <section class=${`card picker ${removing ? "can-drop" : ""} ${removing ? dropClass(INVENTORY) : ""}`}
      aria-label=${`Cards for ${group.name}`} data-drop=${JSON.stringify(INVENTORY)}>
      <div class="row">
        <h2 class="grow">Cards for ${group.name}</h2>
        <span class="muted">${removing ? "Drop here to take the card out"
          : `${group.amount - usedIn(rules, draft, group)} of ${group.amount} free`}</span>
        ${onClose && html`<button type="button" class="small" onClick=${onClose}>Done</button>`}
      </div>
      ${suitable.length === 0
        ? html`<p class="muted">${empty}</p>`
        : html`<${CardFilters} cards=${suitable} rarities=${data.rarities} counted=${Boolean(data.owned)} values=${values} set=${set} />`}
      ${suitable.length > 0 && found.length === 0 && html`<p class="muted">No card matches.</p>`}
      <div class="tiles">${fits.map(tile)}</div>
      ${others.length > 0 && html`
        <h3>Not possible right now</h3>
        <div class="tiles">${others.map(tile)}</div>`}
    </section>`;
}
