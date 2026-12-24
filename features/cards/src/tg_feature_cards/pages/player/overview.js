// A player in the admin area, tab Overview: the numbers at a glance. Changed on the other tabs.

import { html } from "/static/player.js";
import { PlayerData, characterName } from "./data.js";

export function PlayerTab({ player }) {
  return html`<${PlayerData} player=${player}>${({ data }) => html`<${Overview} data=${data} />`}<//>`;
}

function Overview({ data }) {
  const { wins, losses, draws } = data.stats;
  const copies = data.cards.reduce((sum, c) => sum + c.owned, 0);
  const catalog = data.cards.filter((c) => c.known);
  const different = catalog.filter((c) => c.owned > 0).length;
  const fact = (label, value, more) => html`
    <div class="fact"><dt>${label}</dt><dd>${value}${more && html` <span class="muted small">${more}</span>`}</dd></div>`;
  return html`
    <section class="card">
      <dl class="facts">
        ${fact("Active character", characterName(data, data.active_character))}
        ${fact("Cards", copies, `${different} of ${catalog.length} different ones`)}
        ${fact("Duels won", wins)}
        ${fact("Duels lost", losses)}
        ${fact("Duels drawn", draws)}
      </dl>
    </section>`;
}
