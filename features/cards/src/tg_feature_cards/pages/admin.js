// The cards feature's panel in the admin area (/admin): one player's cards, character,
// loadouts and duels, all editable. The admin page imports this module and renders
// PlayerPanel for the selected player; the API is /f/cards/api/admin/ (admins only).

import { html, useState, useEffect, useMemo, api, ActionButton } from "/static/player.js";

const API = "/f/cards/api/admin/players";

export function PlayerPanel({ player }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const base = `${API}/${encodeURIComponent(player.id)}`;

  useEffect(() => {
    api("GET", base).then(setData).catch((e) =>
      setError(e.status === 404 ? "No cards data yet: this player never opened a pack or the cards page." : e.message));
  }, [base]);

  // Runs a change and shows the player's data the server answers with.
  const change = async (method, path, body) => {
    setNotice("");
    try {
      const result = await api(method, `${base}${path}`, body);
      setData(result.data ?? result);
      setError("");
      return result;
    } catch (e) {
      setError(Array.isArray(e.detail) ? e.detail.join(" ") : e.message);
      return null;
    }
  };

  if (!data) return error ? html`<p class="muted">${error}</p>` : html`<p class="muted">Loading…</p>`;
  return html`
    ${error && html`<p class="error">${error}</p>`}
    ${notice && html`<p class="notice">${notice}</p>`}
    <${Overview} data=${data} change=${change} setNotice=${setNotice} />
    <${Inventory} data=${data} change=${change} />
    <${Loadouts} data=${data} change=${change} />
    <${Duels} data=${data} change=${change} />
    <h3>Danger zone</h3>
    <div class="row">
      <${ActionButton} class="danger" action=${() => change("DELETE", "/cards")}
        confirm=${`Take every card and loadout away from ${player.display_name}? Duels stay.`}>
        Take all cards<//>
    </div>`;
}

function Overview({ data, change, setNotice }) {
  const [pack, setPack] = useState(data.packs[0]?.id || "");
  const openPack = async () => {
    const result = await change("POST", `/packs/${encodeURIComponent(pack)}`);
    if (result) setNotice(`Pulled: ${result.cards.join(", ")}`);
  };
  const { wins, losses, draws } = data.stats;
  return html`
    <div class="row">
      <span>Duels: <strong>${wins}</strong> won · <strong>${losses}</strong> lost · <strong>${draws}</strong> drawn</span>
    </div>
    <div class="row">
      <label>Active character
        <select value=${data.active_character}
          onChange=${(e) => change("PUT", "/character", { character: e.target.value })}>
          ${data.characters.map((c) => html`<option value=${c.id} disabled=${!c.playable}>${c.name}${c.playable ? "" : " (not owned)"}</option>`)}
        </select>
      </label>
      ${data.chosen_character && data.chosen_character !== data.active_character && html`
        <span class="muted">Chose ${data.characters.find((c) => c.id === data.chosen_character)?.name || data.chosen_character},
          but doesn't own it: plays the default until they get the card again.</span>`}
    </div>
    ${data.packs.length > 0 && html`
      <div class="row">
        <label>Give a pack
          <select value=${pack} onChange=${(e) => setPack(e.target.value)}>
            ${data.packs.map((p) => html`<option value=${p.id}>${p.name}</option>`)}
          </select>
        </label>
        <${ActionButton} action=${openPack} disabled=${!pack}>Open it for them<//>
        <span class="muted">(not shown on stream)</span>
      </div>`}`;
}

function Inventory({ data, change }) {
  const [ownedOnly, setOwnedOnly] = useState(true);
  const shown = data.cards.filter((c) => !ownedOnly || c.owned > 0);
  const total = data.cards.reduce((sum, c) => sum + c.owned, 0);
  return html`
    <h3>Collection <span class="muted">(${total} owned)</span></h3>
    <label class="row"><input type="checkbox" checked=${ownedOnly}
      onChange=${(e) => setOwnedOnly(e.target.checked)} /> Owned only</label>
    ${shown.length === 0 ? html`<p class="muted">No cards.</p>` : html`
      <table>
        <thead><tr><th>Card</th><th>Kind</th><th>Rarity</th><th class="num">Owned</th></tr></thead>
        <tbody>
          ${shown.map((card) => html`<${CardRow} key=${card.id} card=${card} change=${change} />`)}
        </tbody>
      </table>`}`;
}

function CardRow({ card, change }) {
  const [count, setCount] = useState(String(card.owned));
  useEffect(() => setCount(String(card.owned)), [card.owned]);
  const valid = /^\d+$/.test(count) && Number(count) <= 10000;
  const save = () => change("PUT", `/cards/${encodeURIComponent(card.id)}`, { count: Number(count) });
  return html`
    <tr>
      <td>${card.name}${!card.known && html` <span class="muted">(no longer in the catalog)</span>`}</td>
      <td>${card.kind_name}</td>
      <td style=${{ color: card.color }}>${card.rarity}</td>
      <td class="num">
        <input class="count" value=${count} onInput=${(e) => setCount(e.target.value)} />
        <${ActionButton} class="small" action=${save}
          disabled=${!valid || Number(count) === card.owned}>Set<//>
      </td>
    </tr>`;
}

function Loadouts({ data, change }) {
  const names = useMemo(() => Object.fromEntries(data.cards.map((c) => [c.id, c.name])), [data]);
  const unequip = (character, slot, index) => {
    const slots = { ...character.loadout, [slot]: character.loadout[slot].filter((_, i) => i !== index) };
    return change("PUT", `/loadout/${encodeURIComponent(character.id)}`, { slots });
  };
  return html`
    <h3>Loadouts</h3>
    <p class="muted">Remove equipped cards here; the player equips cards on their own page.</p>
    <table>
      <tbody>
        ${data.characters.map((character) => character.slots.map((slot, i) => html`
          <tr key=${`${character.id}/${slot.id}`}>
            <td>${i === 0 && html`<strong>${character.name}</strong>${character.id === data.active_character && html` <span class="muted">(active)</span>`}`}</td>
            <td class="muted">${slot.name}</td>
            <td>
              ${(character.loadout[slot.id] || []).length === 0 && html`<span class="muted">empty</span>`}
              ${(character.loadout[slot.id] || []).map((id, index) => html`
                <span class="row" style=${{ display: "inline-flex", margin: "0 8px 0 0" }}>
                  ${names[id] || id}
                  <${ActionButton} class="small ghost" action=${() => unequip(character, slot.id, index)}>×<//>
                </span>`)}
            </td>
          </tr>`))}
      </tbody>
    </table>`;
}

function Duels({ data, change }) {
  const results = { win: "Won", loss: "Lost", draw: "Draw" };
  const when = (iso) => new Date(iso).toLocaleString();
  return html`
    <h3>Duels</h3>
    ${data.duels.length === 0 ? html`<p class="muted">No duels.</p>` : html`
      <p class="muted">Deleting a duel changes both players' stats; cards burned in it stay used up.
        ${data.duels.length >= data.duels_shown && ` Showing the latest ${data.duels_shown}.`}</p>
      <table>
        <thead><tr><th>When</th><th>Result</th><th>Opponent</th><th>Characters</th><th></th></tr></thead>
        <tbody>
          ${data.duels.map((d) => html`
            <tr key=${d.id}>
              <td>${when(d.fought_at)}</td>
              <td>${results[d.result]}</td>
              <td>${d.opponent}</td>
              <td class="muted">${d.character} vs ${d.opponent_character}</td>
              <td class="num"><${ActionButton} class="small ghost" confirm="Delete this duel?"
                action=${() => change("DELETE", `/duels/${d.id}`)}>Delete<//></td>
            </tr>`)}
        </tbody>
      </table>
      <div class="row">
        <${ActionButton} class="danger" confirm="Delete ALL duels of this player? Their opponents' stats change too."
          action=${() => change("DELETE", "/duels")}>Delete all duels<//>
      </div>`}`;
}
