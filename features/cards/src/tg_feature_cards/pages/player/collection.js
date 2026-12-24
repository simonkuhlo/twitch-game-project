// A player in the admin area, tab Collection: the cards they own, how many of each, and giving
// them cards and packs. The filters are kept in the address.

import { html, useState, useEffect, ActionButton, Choice, SearchBox, useQueryState } from "/static/player.js";
import { Card, MissingCard } from "../card.js";
import { PlayerData } from "./data.js";

const MAX_COPIES = 10000;
const SORTS = [["", "Rarest first"], ["name", "By name"], ["owned", "Most copies first"]];

export function PlayerTab({ player }) {
  return html`
    <${PlayerData} player=${player}>
      ${({ data, change }) => html`
        <${Give} data=${data} change=${change} />
        <${Collection} player=${player} data=${data} change=${change} />`}
    <//>`;
}

const setCount = (change, card, count) => change("PUT", `/cards/${encodeURIComponent(card.id)}`, { count });

function Give({ data, change }) {
  const [pack, setPack] = useState(data.packs[0]?.id || "");
  const [cardId, setCardId] = useState("");
  const [notice, setNotice] = useState("");
  const known = data.cards.filter((c) => c.known);
  const giveCard = async () => {
    const card = known.find((c) => c.id === cardId);
    setNotice("");
    if (await setCount(change, card, card.owned + 1)) setNotice(`Gave ${card.name}.`);
  };
  const openPack = async () => {
    setNotice("");
    const result = await change("POST", `/packs/${encodeURIComponent(pack)}`);
    if (result) setNotice(`Pulled: ${result.cards.join(", ")}`);
  };
  return html`
    <section class="card">
      <div class="row">
        <select aria-label="Card to give" value=${cardId} onChange=${(e) => setCardId(e.target.value)}>
          <option value="">Give a card…</option>
          ${known.map((c) => html`<option value=${c.id}>${c.name} (${c.rarity} ${c.kind_name})</option>`)}
        </select>
        <${ActionButton} action=${giveCard} disabled=${!cardId}>Give card<//>
        ${data.packs.length > 0 && html`
          <span class="gap"></span>
          <select aria-label="Pack to give" value=${pack} onChange=${(e) => setPack(e.target.value)}>
            ${data.packs.map((p) => html`<option value=${p.id}>${p.name}</option>`)}
          </select>
          <${ActionButton} action=${openPack} disabled=${!pack}>Open pack for them<//>`}
        <span class="muted small">Not shown on stream.</span>
      </div>
      ${notice && html`<p class="notice" role="status">${notice}</p>`}
    </section>`;
}

function Collection({ player, data, change }) {
  const [{ q, kind, rarity, show, sort }, set] = useQueryState({ q: "", kind: "", rarity: "", show: "", sort: "" });
  const total = data.cards.reduce((sum, c) => sum + c.owned, 0);
  const options = (all, pick) => [["", all], ...new Set(data.cards.map(pick))].map((o) => (Array.isArray(o) ? o : [o, o]));
  const needle = q.trim().toLowerCase();
  const shown = data.cards.filter((c) =>
    (show === "all" || c.owned > 0) && (!kind || c.kind_name === kind) && (!rarity || c.rarity === rarity)
    && (!needle || `${c.name} ${c.id}`.toLowerCase().includes(needle)));
  if (sort === "name") shown.sort((a, b) => a.name.localeCompare(b.name));
  if (sort === "owned") shown.sort((a, b) => b.owned - a.owned);
  return html`
    <section class="card">
      <div class="row">
        <${SearchBox} value=${q} placeholder="Search cards" onSearch=${(text) => set({ q: text })} />
        <${Choice} label="Kind" value=${kind} options=${options("All kinds", (c) => c.kind_name)} onChange=${(v) => set({ kind: v })} />
        <${Choice} label="Rarity" value=${rarity} options=${options("All rarities", (c) => c.rarity)} onChange=${(v) => set({ rarity: v })} />
        <${Choice} label="Show" value=${show} options=${[["", "Owned"], ["all", "All cards"]]} onChange=${(v) => set({ show: v })} />
        <${Choice} label="Sort" value=${sort} options=${SORTS} onChange=${(v) => set({ sort: v })} />
        <span class="grow"></span>
        <span class="muted">${total} owned</span>
      </div>
      ${shown.length === 0 && html`<p class="muted">${total === 0 && show !== "all" ? "They own no cards." : "No card matches."}</p>`}
      <div class="owned-cards">
        ${shown.map((card) => html`<${OwnedCard} key=${card.id} card=${card} change=${change} />`)}
      </div>
      ${total > 0 && html`
        <div class="row">
          <${ActionButton} class="danger" action=${() => change("DELETE", "/cards")}
            confirm=${`Take every card and loadout away from ${player.display_name}? Duels stay.`}>Take all cards<//>
        </div>`}
    </section>`;
}

// A card with the number of copies. The number is saved with Enter or on leaving the box.
function OwnedCard({ card, change }) {
  const [text, setText] = useState(String(card.owned));
  const [busy, setBusy] = useState(false);
  useEffect(() => setText(String(card.owned)), [card.owned]);
  const most = card.known ? MAX_COPIES : card.owned; // one that is gone can only be taken away
  const save = async (count) => {
    if (count === card.owned || busy) return;
    setBusy(true);
    if (!await setCount(change, card, count)) setText(String(card.owned));
    setBusy(false);
  };
  const typed = () => {
    if (/^\d+$/.test(text) && Number(text) <= most) save(Number(text)); else setText(String(card.owned));
  };
  return html`
    <div class=${card.owned > 0 ? "owned-card" : "owned-card none"} role="group" aria-label=${card.name}>
      ${card.known
        ? html`<${Card} card=${card} rarity=${card} variant="compact" />`
        : html`<${MissingCard} id=${card.id} /><span class="muted small">No longer in the catalog</span>`}
      <div class="copies">
        <button class="small ghost" title="One less" disabled=${busy || card.owned === 0} onClick=${() => save(card.owned - 1)}>−</button>
        <input aria-label=${`Copies of ${card.name}`} inputmode="numeric" value=${text} disabled=${busy}
          onInput=${(e) => setText(e.target.value)} onBlur=${typed} onKeyDown=${(e) => { if (e.key === "Enter") typed(); }} />
        <button class="small ghost" title="One more" disabled=${busy || card.owned >= most} onClick=${() => save(card.owned + 1)}>+</button>
      </div>
    </div>`;
}
