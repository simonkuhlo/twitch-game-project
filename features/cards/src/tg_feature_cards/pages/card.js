// The card face: one card, in one of two variants. Used by the inventory, the loadout and
// the drag ghost. It only draws the card; counts, buttons and drag handlers belong to the
// page around it (app.js).
//
//   detailed   header (name, size), image, info bar (kind, rarity), details (by kind). The
//              details have pages, e.g. stats and passive, with tabs to switch between them.
//   compact    image, name. Default size from card.css; the page may stretch it, e.g. over
//              several loadout cells.
//
// The details differ by kind: add or change an entry of PAGES for a kind's own pages.
// The overlay's card faces (assets/cues/card-detailed.html, card-compact.html) have the same
// rows and fields, but no pages (nobody can click there): the passive is below the stats. The
// overlay's compact card adds one line by kind.

import { html, useState } from "/static/player.js";

export function Card({ card, rarity, variant = "detailed" }) {
  const style = `--rarity: ${rarity?.color || "var(--muted)"}`;
  const classes = `card-face ${variant} kind-${card.kind}`;
  if (variant === "compact") {
    return html`
      <div class=${classes} style=${style} title=${card.name}>
        <${Picture} card=${card} />
        <div class="card-name">${card.name}</div>
      </div>`;
  }
  return html`
    <div class=${classes} style=${style}>
      <div class="card-header">
        <span class="card-name">${card.name}</span>
        ${card.size != null && html`<span class="card-size" title="Slot size">${card.size}</span>`}
      </div>
      <${Picture} card=${card} />
      <div class="card-info">
        <span>${card.kind_name}</span>
        <span class="card-rarity">${rarity?.name || card.rarity}</span>
      </div>
      <${Details} card=${card} />
    </div>`;
}

// The image, with a label on it if players can't use the card (a trophy).
const Picture = ({ card }) => html`
  <div class="card-image">
    <img src=${card.image} alt="" draggable=${false} />
    ${card.restriction && html`<span class="card-restriction">${card.restriction}</span>`}
  </div>`;

// A card the page doesn't know (e.g. removed from the catalog), in the compact size.
export function MissingCard({ id }) {
  return html`
    <div class="card-face compact missing">
      <div class="card-name">${id}</div>
    </div>`;
}

// --- details -----------------------------------------------------------------------

// The tabs, also for a single page so that every card looks alike, and the current page of the
// card's details. The tabs are buttons, so pressing one doesn't start a drag (drag.js).
function Details({ card }) {
  const [current, setCurrent] = useState(0);
  const pages = (PAGES[card.kind] || descriptionPages)(card);
  const page = pages[current] || pages[0];
  return html`
    ${pages.length > 0 && html`
      <div class="card-tabs">
        ${pages.map((p, i) => html`
          <button type="button" aria-pressed=${p === page} onClick=${() => setCurrent(i)}>${p.label}</button>`)}
      </div>`}
    <div class="card-details">${page?.content}</div>`;
}

// The pages by kind: lists of { label, content }, without the ones the card has nothing for.

function descriptionPages(card) {
  return card.description
    ? [{ label: "Info", content: html`<p class="card-text">${card.description}</p>` }]
    : [];
}

function passivePages({ passive }) {
  if (!passive) return [];
  return [{
    label: "Passive",
    content: html`<b class="card-passive">${passive.name}</b><p class="card-text">${passive.description}</p>`,
  }];
}

function weaponPages(card) {
  const w = card.weapon;
  const stats = w && html`
    <${StatTable} rows=${[
      ["Type", w.weapon_type],
      ["Fires", w.fire_mode],
      ["Damage", w.damage],
      ["Accuracy", `${w.accuracy}%`],
      ["Cycle", `${card.action.cycle_time}s`],
      ["Reload", `${w.reload_time}s`],
      ["Ammo", w.max_loaded_ammo],
      ["Crit", `×${w.crit_multiplier}`],
    ]} />`;
  const { conditions } = card.action;
  const use = conditions.length ? [{ label: "Use", content: html`<${Conditions} list=${conditions} />` }] : [];
  return [...statsPages(stats), ...use, ...passivePages(card), ...descriptionPages(card)];
}

function actionPages(card) {
  const { cycle_time, conditions } = card.action;
  const use = html`<${StatTable} rows=${[["Cycle", `${cycle_time}s`]]} /><${Conditions} list=${conditions} />`;
  return [...descriptionPages(card), { label: "Use", content: use }, ...passivePages(card)];
}

// When an action card can be used.
const Conditions = ({ list }) => list.map((text) => html`<p class="card-text">${text}</p>`);

function characterPages(card) {
  const c = card.character;
  const stats = c && html`
    <div class="card-columns">
      <${StatTable} rows=${[
        ["Health", c.stats.max_health],
        ["Accuracy", `${c.stats.accuracy}%`],
        ["Crit", `${c.stats.crit_chance}%`],
        ["Acts", `${c.stats.action_rate}s`],
      ]} />
      <${StatTable} rows=${c.slots.map((s) => [s.name, s.amount])} />
    </div>`;
  return [...statsPages(stats), ...passivePages(card), ...descriptionPages(card)];
}

const statsPages = (content) => (content ? [{ label: "Stats", content }] : []);

function StatTable({ rows }) {
  return html`
    <table class="card-stats">
      <tbody>
        ${rows.map(([label, value]) => html`<tr><th>${label}</th><td>${value}</td></tr>`)}
      </tbody>
    </table>`;
}

const PAGES = {
  weapon: weaponPages,
  action: actionPages,
  passive: descriptionPages,
  consumable: descriptionPages,
  character: characterPages,
  boss: characterPages,
};
