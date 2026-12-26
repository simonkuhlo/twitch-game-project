// A player in the admin area, tab Boss fights: those they took part in, to look at and to delete.

import { html, ActionButton, DataTable } from "/static/player.js";
import { PlayerData } from "./data.js";

const OUTCOMES = { won: "Won", lost: "Lost", time_up: "Time was up", draw: "Draw" };

export function PlayerTab({ player }) {
  return html`
    <${PlayerData} player=${player}>
      ${({ data, change }) => html`<${BossFights} data=${data} change=${change} />`}
    <//>`;
}

const bossLeft = (f) =>
  f.boss_health > 0 ? `${Math.ceil((100 * f.boss_health) / f.boss_max_health)}% health left` : "dead";

const joined = (f) => (f.joined_at > 0 ? `after ${Math.round(f.joined_at)}s` : "at the start");

const ended = (f) => (f.health > 0 ? `alive, ${Math.ceil(f.health)} health` : "died");

function BossFights({ data, change }) {
  const fights = data.boss_fights;
  const columns = [
    { key: "when", title: "When", cell: (f) => new Date(f.fought_at).toLocaleString() },
    { key: "outcome", title: "Result", cell: (f) => OUTCOMES[f.outcome] },
    { key: "boss", title: "Boss", cell: (f) => html`${f.boss} <span class="muted">${bossLeft(f)}</span>` },
    { key: "fighters", title: "Fighters", numeric: true, cell: (f) => f.fighters },
    { key: "duration", title: "Length", numeric: true, cell: (f) => `${Math.round(f.duration)}s` },
    { key: "character", title: "Played", cell: (f) => f.character },
    { key: "joined", title: "Joined", cell: joined },
    { key: "ended", title: "At the end", cell: ended },
    { key: "delete", title: "", numeric: true, cell: (f) => html`
      <${ActionButton} class="small ghost" confirm="Delete this boss fight for this player?" action=${() => change("DELETE", `/boss_fights/${f.id}`)}>Delete<//>` },
  ];
  return html`
    <section class="card">
      ${fights.length > 0 && html`
        <div class="row">
          <p class="muted grow">Deleting a boss fight removes only this player from it; the others keep theirs. Cards burned in it stay used up.
            ${fights.length >= data.boss_fights_shown && ` Showing the latest ${data.boss_fights_shown}.`}</p>
          <${ActionButton} class="danger" confirm="Delete ALL boss fights of this player?"
            action=${() => change("DELETE", "/boss_fights")}>Delete all boss fights<//>
        </div>`}
      <${DataTable} columns=${columns} rows=${fights} empty="No boss fights." />
    </section>`;
}
