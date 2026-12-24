// A player in the admin area, tab Duels: their latest duels, to look at and to delete.

import { html, ActionButton, DataTable } from "/static/player.js";
import { PlayerData } from "./data.js";

const RESULTS = { win: "Won", loss: "Lost", draw: "Draw" };

export function PlayerTab({ player }) {
  return html`
    <${PlayerData} player=${player}>
      ${({ data, change }) => html`<${Duels} data=${data} change=${change} />`}
    <//>`;
}

function Duels({ data, change }) {
  const { wins, losses, draws } = data.stats;
  const columns = [
    { key: "when", title: "When", cell: (d) => new Date(d.fought_at).toLocaleString() },
    { key: "result", title: "Result", cell: (d) => RESULTS[d.result] },
    { key: "opponent", title: "Opponent", cell: (d) => d.opponent },
    { key: "characters", title: "Characters", cell: (d) => html`<span class="muted">${d.character} vs ${d.opponent_character}</span>` },
    { key: "delete", title: "", numeric: true, cell: (d) => html`
      <${ActionButton} class="small ghost" confirm="Delete this duel?" action=${() => change("DELETE", `/duels/${d.id}`)}>Delete<//>` },
  ];
  return html`
    <section class="card">
      <div class="row">
        <span class="grow"><strong>${wins}</strong> won · <strong>${losses}</strong> lost · <strong>${draws}</strong> drawn</span>
        ${data.duels.length > 0 && html`
          <${ActionButton} class="danger" confirm="Delete ALL duels of this player? Their opponents' stats change too."
            action=${() => change("DELETE", "/duels")}>Delete all duels<//>`}
      </div>
      ${data.duels.length > 0 && html`
        <p class="muted">Deleting a duel changes both players' stats; cards burned in it stay used up.
          ${data.duels.length >= data.duels_shown && ` Showing the latest ${data.duels_shown}.`}</p>`}
      <${DataTable} columns=${columns} rows=${data.duels} empty="No duels." />
    </section>`;
}
