// The cards feature's player page: choose a character, equip cards, see the collection
// and the viewer's duels.
//
// Uses the shared helpers of the player page (served by the game host at /static/) and this
// feature's API at /f/cards/api/. The server checks every rule again when saving; the checks
// here only keep the buttons honest.

import { html, render, useState, useEffect, useMemo, api, Page } from "/static/player.js";

const API = "/f/cards/api";

function App() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("GET", `${API}/player`).then(setData).catch((e) => setError(e.message));
  }, []);
  if (error) return html`<p class="error">${error}</p>`;
  if (!data) return html`<p class="muted">Loading your cards…</p>`;
  return html`<${Cards} data=${data} setData=${setData} />`;
}

function Cards({ data, setData }) {
  const cards = useMemo(() => Object.fromEntries(data.cards.map((c) => [c.id, c])), [data]);
  const rarities = useMemo(() => Object.fromEntries(data.rarities.map((r) => [r.key, r])), [data]);
  const character = data.characters.find((c) => c.id === data.active_character);
  // The loadout being edited; saved explicitly.
  const [draft, setDraft] = useState(() => copy(data.loadouts[character.id]));
  const [problems, setProblems] = useState([]);
  const [saving, setSaving] = useState(false);
  useEffect(() => { setDraft(copy(data.loadouts[character.id])); setProblems([]); }, [data]);

  const saved = data.loadouts[character.id];
  const changed = JSON.stringify(normalize(draft, character)) !== JSON.stringify(normalize(saved, character));
  const equippedCount = countEquipped(draft);
  const free = (id) => (data.owned[id] || 0) - (equippedCount[id] || 0);
  const used = (group) => (draft[group.id] || []).reduce((sum, id) => sum + (cards[id]?.size || 1), 0);
  const fits = (group, card) =>
    (group.kinds.length === 0 || group.kinds.includes(card.kind)) && used(group) + card.size <= group.amount;

  const equip = (group, card) => setDraft({ ...draft, [group.id]: [...(draft[group.id] || []), card.id] });
  const unequip = (group, index) =>
    setDraft({ ...draft, [group.id]: draft[group.id].filter((_, i) => i !== index) });

  const save = async () => {
    setSaving(true);
    try {
      setData(await api("PUT", `${API}/loadout/${character.id}`, { slots: normalize(draft, character) }));
    } catch (e) {
      setProblems(Array.isArray(e.detail) ? e.detail : [e.message]);
    } finally {
      setSaving(false);
    }
  };
  const choose = async (id) => {
    try {
      setData(await api("PUT", `${API}/character`, { character: id }));
    } catch (e) {
      setProblems(Array.isArray(e.detail) ? e.detail : [e.message]);
    }
  };

  return html`
    <${Characters} data=${data} onChoose=${choose} locked=${changed} />
    <section class="card">
      <div class="row">
        <h2 class="grow">${character.name}'s loadout</h2>
        ${changed && html`<span class="muted">Unsaved changes</span>`}
        <button class="ghost" disabled=${!changed || saving} onClick=${() => { setDraft(copy(saved)); setProblems([]); }}>Undo</button>
        <button disabled=${!changed || saving} onClick=${save}>Save</button>
      </div>
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p}</li>`)}</ul>`}
      <div class="groups">
        ${character.slots.map((group) => html`
          <div class="group">
            <div class="group-head">
              <b>${group.name}</b>
              <span class="muted">${used(group)} / ${group.amount}</span>
              <span class="muted small">${group.kinds.length ? group.kinds.map(kindName(data)).join(", ") : "any card"}</span>
            </div>
            <div class="slots">
              ${(draft[group.id] || []).map((id, index) => cards[id] && html`
                <${CardTile} card=${cards[id]} rarity=${rarities[cards[id].rarity]} small>
                  <button class="small ghost" onClick=${() => unequip(group, index)}>Remove</button>
                <//>`)}
              ${used(group) < group.amount && html`<div class="empty-slot">empty</div>`}
            </div>
          </div>`)}
      </div>
    </section>
    <${Collection} data=${data} cards=${cards} rarities=${rarities} free=${free}
      groups=${character.slots} fits=${fits} onEquip=${equip} />
    <${Duels} duels=${data.duels} />`;
}

function Duels({ duels }) {
  const { wins, losses, draws } = duels.stats;
  const fought = wins + losses + draws;
  const results = { win: "Won", loss: "Lost", draw: "Draw" };
  return html`
    <section class="card">
      <h2>Duels</h2>
      ${fought === 0 ? html`<p class="muted">No duels yet. Challenge someone in chat with !duel.</p>` : html`
        <div class="duel-stats">
          <div><b>${wins}</b><span class="muted small">won</span></div>
          <div><b>${losses}</b><span class="muted small">lost</span></div>
          <div><b>${draws}</b><span class="muted small">drawn</span></div>
          <div><b>${Math.round((wins / fought) * 100)}%</b><span class="muted small">win rate</span></div>
        </div>
        ${duels.history.length > 0 && html`
          <table class="duels">
            <tbody>
              ${duels.history.map((d) => html`
                <tr key=${d.id}>
                  <td class=${`result ${d.result}`}>${results[d.result]}</td>
                  <td>vs <b>${d.opponent}</b></td>
                  <td class="muted small">${d.character} vs ${d.opponent_character} · ${Math.round(d.duration)}s</td>
                  <td class="muted small">${new Date(d.fought_at).toLocaleString()}</td>
                </tr>`)}
            </tbody>
          </table>`}`}
    </section>`;
}

function Characters({ data, onChoose, locked }) {
  if (data.characters.length < 2) return null;
  return html`
    <section class="card">
      <h2>Character</h2>
      <div class="characters">
        ${data.characters.map((c) => html`
          <div class=${`character ${c.id === data.active_character ? "active" : ""}`}>
            <b>${c.name}</b>
            <span class="muted small">
              ${c.stats.max_health} health · ${c.stats.accuracy}% accuracy · ${c.stats.crit_chance}% crit ·
              acts every ${c.stats.action_rate}s
            </span>
            <span class="muted small">${c.slots.map((s) => `${s.name} ${s.amount}`).join(" · ")}</span>
            ${c.id === data.active_character
              ? html`<span class="badge">Active</span>`
              : html`<button class="small" disabled=${locked} title=${locked ? "Save or undo your changes first" : ""}
                  onClick=${() => onChoose(c.id)}>Play as ${c.name}</button>`}
          </div>`)}
      </div>
    </section>`;
}

function Collection({ data, cards, rarities, free, groups, fits, onEquip }) {
  const [kind, setKind] = useState("all");
  const kinds = [...new Set(data.cards.map((c) => c.kind))];
  const shown = data.cards.filter((c) => kind === "all" || c.kind === kind);
  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">Collection</h2>
        ${kinds.length > 1 && html`
          <div class="tabs">
            ${["all", ...kinds].map((k) => html`
              <button class=${`small ${k === kind ? "" : "ghost"}`} onClick=${() => setKind(k)}>
                ${k === "all" ? "All" : kindName(data)(k)}
              </button>`)}
          </div>`}
      </div>
      ${data.cards.length === 0 && html`<p class="muted">No cards yet. Open a pack on stream!</p>`}
      <div class="grid">
        ${shown.map((card) => {
          const targets = groups.filter((g) => fits(g, card));
          const left = free(card.id);
          return html`
            <${CardTile} card=${card} rarity=${rarities[card.rarity]} count=${data.owned[card.id]}>
              <span class="muted small">${left} of ${data.owned[card.id]} free</span>
              ${left > 0 && targets.length > 0 && html`
                <select onChange=${(e) => { const g = groups.find((x) => x.id === e.target.value); e.target.value = ""; if (g) onEquip(g, card); }}>
                  <option value="">Equip to…</option>
                  ${targets.map((g) => html`<option value=${g.id}>${g.name}</option>`)}
                </select>`}
            <//>`;
        })}
      </div>
    </section>`;
}

function CardTile({ card, rarity, count, small, children }) {
  const color = rarity?.color || "#888";
  return html`
    <div class=${`tile ${small ? "small" : ""}`} style=${`--rarity: ${color}`} title=${card.description}>
      <img src=${card.image} alt="" />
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

// --- helpers -------------------------------------------------------------------

const copy = (loadout) => JSON.parse(JSON.stringify(loadout || {}));

// Every group of the character, in order, without others: what the server expects.
const normalize = (loadout, character) =>
  Object.fromEntries(character.slots.map((g) => [g.id, loadout[g.id] || []]));

function countEquipped(loadout) {
  const counts = {};
  for (const ids of Object.values(loadout)) for (const id of ids) counts[id] = (counts[id] || 0) + 1;
  return counts;
}

const kindName = (data) => (kind) => data.cards.find((c) => c.kind === kind)?.kind_name
  || { weapon: "Weapon", trait: "Trait", burn_trait: "Burn trait" }[kind] || kind;

render(html`<${Page} feature="cards" title="Your cards"><${App} /><//>`, document.getElementById("app"));
