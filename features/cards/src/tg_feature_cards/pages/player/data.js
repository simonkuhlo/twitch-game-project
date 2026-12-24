// What the cards tabs of a player in the admin area share: loading the player's data from
// /f/cards/api/admin/players/<id>, and changing it.

import { html, useState, useEffect, api, loadStyles } from "/static/player.js";

loadStyles("/f/cards/admin-tools.css");
loadStyles("/f/cards/card.css");

// Loads the player and shows `children({ data, change })`. change(method, path, body) sends a
// change, shows the data the server answers with, and returns the answer (null: refused, the
// reason is shown).
export function PlayerData({ player, children }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const base = `/f/cards/api/admin/players/${encodeURIComponent(player.id)}`;

  useEffect(() => {
    api("GET", base).then(setData).catch((e) =>
      setError(e.status === 404 ? "No cards data yet: this player never opened a pack or the cards page." : e.message));
  }, [base]);

  const change = async (method, path, body) => {
    try {
      const result = await api(method, `${base}${path}`, body);
      setData(result.data ?? result);
      setError("");
      return result;
    } catch (e) {
      setError(Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d).join(" ") : e.message);
      return null;
    }
  };

  return html`
    ${error && html`<p class=${data ? "error" : "muted"} role="alert">${error}</p>`}
    ${data ? children({ data, change }) : !error && html`<p class="muted">Loading…</p>`}`;
}

export const characterName = (data, id) => data.characters.find((c) => c.id === id)?.name || id;
