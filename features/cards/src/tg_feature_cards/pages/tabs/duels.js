// The Duels tab: the viewer's results and their latest duels.

import { html } from "/static/player.js";

const RESULTS = { win: "Won", loss: "Lost", draw: "Draw" };

export function Duels({ data }) {
  const { stats: { wins, losses, draws }, history } = data.duels;
  const fought = wins + losses + draws;
  if (fought === 0) {
    return html`<section class="card"><p class="muted">No duels yet. Challenge someone in chat with !duel.</p></section>`;
  }
  return html`
    <section class="card">
      <div class="duel-stats">
        <div><b>${wins}</b><span class="muted small">won</span></div>
        <div><b>${losses}</b><span class="muted small">lost</span></div>
        <div><b>${draws}</b><span class="muted small">drawn</span></div>
        <div><b>${Math.round((wins / fought) * 100)}%</b><span class="muted small">win rate</span></div>
      </div>
      ${history.length > 0 && html`
        <table class="duels">
          <tbody>
            ${history.map((d) => html`
              <tr key=${d.id}>
                <td class=${`result ${d.result}`}>${RESULTS[d.result]}</td>
                <td>vs <b>${d.opponent}</b></td>
                <td class="muted small">${d.character} vs ${d.opponent_character} · ${Math.round(d.duration)}s</td>
                <td class="muted small">${new Date(d.fought_at).toLocaleString()}</td>
              </tr>`)}
          </tbody>
        </table>`}
    </section>`;
}
