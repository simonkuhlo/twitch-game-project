// The card tile: one card, used by the collection and the loadout.
// `small` is the compact visual variant (loadout/drag ghost); the full version shows
// weapon stats and description. `drag` carries drag-and-drop handlers when the card is draggable.

import { html } from "/static/player.js";

export function CardTile({ card, rarity, count, small, drag = {}, children }) {
  const color = rarity?.color || "#888";
  return html`
    <div class=${`tile ${small ? "small" : ""}`} style=${`--rarity: ${color}`} title=${card.description} ...${drag}>
      <img src=${card.image} alt="" draggable=${false} />
      <div class="name">${card.name}${count > 1 ? html` <span class="count">×${count}</span>` : ""}</div>
      <div class="meta">${rarity?.name || card.rarity} · ${card.kind_name}${card.size > 1 ? ` · size ${card.size}` : ""}</div>
      ${!small && card.weapon && html`
        <div class="stats small">
          ${card.weapon.damage} dmg · ${card.weapon.accuracy}% acc · ${card.weapon.cycle_time}s ·
          ${card.weapon.max_loaded_ammo} ammo
        </div>`}
      ${!small && card.description && html`<div class="desc small">${card.description}</div>`}
      <div class="actions">${children}</div>
    </div>`;
}
