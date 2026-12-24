// A player in the admin area, tab Characters: the characters they can play, which one is
// active, and each one's loadout.

import { html, useMemo, ActionButton } from "/static/player.js";
import { Card, MissingCard } from "../card.js";
import { cellsOf, usedIn } from "../loadout.js";
import { PlayerData, characterName } from "./data.js";

export function PlayerTab({ player }) {
  return html`
    <${PlayerData} player=${player}>
      ${({ data, change }) => html`<${Characters} data=${data} change=${change} />`}
    <//>`;
}

function Characters({ data, change }) {
  const cards = useMemo(() => Object.fromEntries(data.cards.map((c) => [c.id, c])), [data]);
  // A character they no longer own is only of interest while its loadout is kept.
  const shown = data.characters
    .filter((c) => c.playable || Object.values(c.loadout).some((ids) => ids.length > 0))
    .sort((a, b) => (b.id === data.active_character) - (a.id === data.active_character) || b.playable - a.playable);
  const { chosen_character: chosen, active_character: active } = data;
  return html`
    ${chosen && chosen !== active && html`
      <p class="notice">They chose ${characterName(data, chosen)}, but don't own it: they play the default character
        until they get the card again.</p>`}
    ${shown.map((character) => html`
      <${Character} key=${character.id} character=${character} active=${character.id === active} cards=${cards} change=${change} />`)}
    <p class="muted">Give a character's card on the Collection tab to let them play it. They equip cards on their own page.</p>`;
}

function Character({ character, active, cards, change }) {
  const card = cards[character.id];
  const { slots: groups, loadout } = character;
  const rules = { groups, cards };
  const equipped = groups.some((group) => loadout[group.id]?.length > 0);
  const unequip = (slot, index) => {
    const slots = { ...character.loadout, [slot]: character.loadout[slot].filter((_, i) => i !== index) };
    return change("PUT", `/loadout/${encodeURIComponent(character.id)}`, { slots });
  };
  return html`
    <section class="card admin-character" aria-label=${character.name}>
      ${card && html`<${Card} card=${card} rarity=${card} variant="compact" />`}
      <div class="grow">
        <div class="row">
          <h3 class="grow">${character.name}</h3>
          ${active ? html`<b>Active</b>`
            : character.playable
              ? html`<${ActionButton} class="small" action=${() => change("PUT", "/character", { character: character.id })}>Make active<//>`
              : html`<span class="muted">Not owned any more, the loadout is kept</span>`}
        </div>
        ${equipped
          ? html`
            <div class="slot-groups">
              ${groups.map((group) => html`
                <div class="slot-group" key=${group.id} role="group" aria-label=${group.name} style=${`--slots: ${group.amount}`}>
                  <div class="group-head">
                    <b>${group.name}</b>
                    <span class="muted">${usedIn(rules, loadout, group)} / ${group.amount}</span>
                  </div>
                  <div class="cells">
                    ${cellsOf(rules, loadout, group).map((cell) => html`
                      <${Cell} cell=${cell} card=${cards[cell.cardId]} unequip=${() => unequip(group.id, cell.index)} />`)}
                  </div>
                </div>`)}
            </div>`
          : html`
            <p class="muted">Nothing equipped. Slots: ${groups.map((group) => `${group.name} ${group.amount}`).join(" · ")}</p>`}
      </div>
    </section>`;
}

// A free slot, or an equipped card over as many slots as it takes.
function Cell({ cell, card, unequip }) {
  if (cell.cardId === null) return html`<div class="cell empty-slot">empty</div>`;
  return html`
    <div class="cell" style=${`grid-column: span ${cell.span}`}>
      ${card ? html`<${Card} card=${card} rarity=${card} variant="compact" />` : html`<${MissingCard} id=${cell.cardId} />`}
      <${ActionButton} class="small ghost" title=${`Unequip ${card?.name || cell.cardId}`} action=${unequip}>×<//>
    </div>`;
}
