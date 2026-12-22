// The card face: one card, in one of two variants. Used by the collection, the loadout and
// the drag ghost. It only draws the card; counts, buttons and drag handlers belong to the
// page around it (app.js).
//
//   detailed   header (name, size), image, info bar (kind, rarity), details (by kind)
//   compact    image, name. Default size from card.css; the page may stretch it, e.g. over
//              several loadout cells.
//
// The details row differs by kind: add or change an entry of DETAILS for a kind's own look.
// The overlay's card faces (assets/cues/card-detailed.html, card-compact.html) have the same
// rows and fields; the overlay's compact card adds one line by kind.

import { html } from "/static/player.js";

export function Card({ card, rarity, variant = "detailed" }) {
  const style = `--rarity: ${rarity?.color || "#888"}`;
  const classes = `card-face ${variant} kind-${card.kind}`;
  if (variant === "compact") {
    return html`
      <div class=${classes} style=${style} title=${card.name}>
        <div class="card-image"><img src=${card.image} alt="" draggable=${false} /></div>
        <div class="card-name">${card.name}</div>
      </div>`;
  }
  const Details = DETAILS[card.kind] || Description;
  return html`
    <div class=${classes} style=${style}>
      <div class="card-header">
        <span class="card-name">${card.name}</span>
        ${card.size != null && html`<span class="card-size" title="Slot size">${card.size}</span>`}
      </div>
      <div class="card-image"><img src=${card.image} alt="" draggable=${false} /></div>
      <div class="card-info">
        <span>${card.kind_name}</span>
        <span class="card-rarity">${rarity?.name || card.rarity}</span>
      </div>
      <div class="card-details"><${Details} card=${card} /></div>
    </div>`;
}

// A card the page doesn't know (e.g. removed from the catalog), in the compact size.
export function MissingCard({ id }) {
  return html`
    <div class="card-face compact missing">
      <div class="card-name">${id}</div>
    </div>`;
}

// --- details by kind ---------------------------------------------------------------

function Description({ card }) {
  return html`<p class="card-description">${card.description}</p>`;
}

function WeaponDetails({ card }) {
  const w = card.weapon;
  if (!w) return html`<${Description} card=${card} />`;
  return html`
    <${StatTable} rows=${[
      ["Type", w.weapon_type],
      ["Action", w.action_type],
      ["Damage", w.damage],
      ["Accuracy", `${w.accuracy}%`],
      ["Cycle", `${w.cycle_time}s`],
      ["Reload", `${w.reload_time}s`],
      ["Ammo", w.max_loaded_ammo],
      ["Crit", `×${w.crit_multiplier}`],
    ]} />
    <${Passive} passive=${card.passive} />`;
}

function CharacterDetails({ card }) {
  const c = card.character;
  if (!c) return html`<${Description} card=${card} />`;
  return html`
    <div class="card-columns">
      <${StatTable} rows=${[
        ["Health", c.stats.max_health],
        ["Accuracy", `${c.stats.accuracy}%`],
        ["Crit", `${c.stats.crit_chance}%`],
        ["Acts", `${c.stats.action_rate}s`],
      ]} />
      <${StatTable} rows=${c.slots.map((s) => [s.name, s.amount])} />
    </div>
    <${Passive} passive=${card.passive} />`;
}

// A weapon's or character's passive. The text is cut off when long; hovering shows all of it.
function Passive({ passive }) {
  if (!passive) return null;
  return html`
    <div class="card-passive" title=${`${passive.name}: ${passive.description}`}>
      <b>${passive.name}</b>
      <p>${passive.description}</p>
    </div>`;
}

function StatTable({ rows }) {
  return html`
    <table class="card-stats">
      <tbody>
        ${rows.map(([label, value]) => html`<tr><th>${label}</th><td>${value}</td></tr>`)}
      </tbody>
    </table>`;
}

const DETAILS = {
  weapon: WeaponDetails,
  trait: Description,
  burn_trait: Description,
  character: CharacterDetails,
};
