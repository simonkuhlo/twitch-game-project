// The Loadout tab: one character's slots, and a picker with the cards for the selected row.
//
// On a wide screen both are side by side and the slots stay in place while the cards scroll.
// On a narrow one the page shows the slots, and selecting a row opens the picker over them.
//
// Cards are equipped with a click, or by drag and drop (drag.js); both follow the same rules
// (../loadout.js). The server checks every rule again when saving. Until then all changes are
// a draft, so that no duel is fought with a half-finished loadout.

import {
  html, useEffect, useMemo, useRef, useState, api, navigate, useLeaveGuard, useLocation, useQueryState,
} from "/static/player.js";
import { useDrag } from "../drag.js";
import { accepts, applyDrop, canDropInto, cellsOf, copy, freeCopies, placement, usedIn } from "../loadout.js";
import { Card, MissingCard } from "../card.js";
import { CardDialog } from "./details.js";
import { CardFilters, FILTERS, NO_FILTERS, filterCards } from "./filters.js";

const API = "/f/cards/api";
const NARROW = window.matchMedia("(max-width: 900px)"); // the same width as in cards.css
const COLLECTION = { collection: true };

const problemsOf = (e) => (Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d) : [e.message]);

export function Loadout({ data, setData, base, rest }) {
  const id = rest[0];
  const character = data.characters.find((c) => c.id === id);
  const url = (c) => `${base}/${encodeURIComponent(c)}`;
  // The address always says whose loadout it is: another character may become the active one.
  useEffect(() => { if (!id) navigate(url(data.active_character), { replace: true }); }, [id]);
  if (!id) return null;
  return html`
    ${data.characters.length > 1 && html`
      <nav class="tab-links characters" aria-label="Characters">
        ${data.characters.map((c) => html`
          <a href=${url(c.id)} aria-current=${c === character ? "page" : undefined}>
            ${c.name}${c.id === data.active_character && html` <span class="badge">Active</span>`}</a>`)}
      </nav>`}
    ${character
      ? html`<${Editor} key=${id} character=${character} data=${data} setData=${setData} />`
      : html`<section class="card"><p>You can't play this character. <a href=${url(data.active_character)}>Go to the active one</a>.</p></section>`}`;
}

function Editor({ character, data, setData }) {
  const groups = character.slots;
  const cards = useMemo(() => Object.fromEntries(data.cards.map((c) => [c.id, c])), [data]);
  const rarities = useMemo(() => Object.fromEntries(data.rarities.map((r) => [r.key, r])), [data]);
  const rules = { groups, cards, owned: data.owned };

  const saved = data.loadouts[character.id];
  const [draft, setDraft] = useState(() => copy(saved));
  const [problems, setProblems] = useState([]);
  const [saving, setSaving] = useState(false);
  const changed = JSON.stringify(normalize(draft, character)) !== JSON.stringify(normalize(saved, character));
  const dirty = useRef(false);
  dirty.current = changed;
  useLeaveGuard(() => dirty.current, () => `Discard the changes to ${character.name}'s loadout?`);

  const { path } = useLocation();
  const narrow = useNarrow();
  const [values, set] = useQueryState({ ...FILTERS, row: "" });
  const [firstRow] = useState(() => (groups.find((g) => usedIn(rules, draft, g) < g.amount) || groups[0])?.id);
  const row = groups.find((g) => g.id === values.row) || (narrow ? null : groups.find((g) => g.id === firstRow));
  const opened = useRef(false); // whether Back closes the picker (narrow screens)
  const select = (group) => {
    if (group === row) return;
    if (!narrow) { set({ ...NO_FILTERS, row: group.id }); return; }
    opened.current = navigate(`${path}?row=${encodeURIComponent(group.id)}`);
  };
  const close = () => {
    if (opened.current) history.back(); else set({ ...NO_FILTERS, row: "" });
    opened.current = false;
  };

  const [details, setDetails] = useState(null);
  const drop = (source, target) => {
    const next = applyDrop(rules, draft, source, target);
    if (next) setDraft(next);
  };
  const { drag, draggable } = useDrag(drop);
  // How a drop target looks while something is dragged over it.
  const dropClass = (target) => {
    if (!drag || JSON.stringify(drag.over) !== JSON.stringify(target)) return "";
    return applyDrop(rules, draft, drag.source, target) ? "drop-ok" : "drop-no";
  };

  const save = async () => {
    setSaving(true);
    try {
      const next = await api("PUT", `${API}/loadout/${encodeURIComponent(character.id)}`, { slots: normalize(draft, character) });
      setData(next);
      setDraft(copy(next.loadouts[character.id]));
      setProblems([]);
    } catch (e) {
      setProblems(problemsOf(e));
      // Cards may be gone since the page was loaded (a burn trait used up in a duel).
      if (e.status === 422) api("GET", `${API}/player`).then(setData).catch(() => {});
    } finally {
      setSaving(false);
    }
  };
  const undo = () => { setDraft(copy(saved)); setProblems([]); };
  const play = async () => {
    try {
      setData(await api("PUT", `${API}/character`, { character: character.id }));
      setProblems([]);
    } catch (e) {
      setProblems(problemsOf(e));
    }
  };

  const shared = { rules, draft, cards, rarities, drag, draggable, dropClass, drop, showDetails: setDetails };
  const picker = row && html`
    <${Picker} key=${row.id} group=${row} data=${data} values=${values} set=${set} ...${shared} />`;
  return html`
    <div class="editor">
      <div class="slots-pane">
        <section class="card">
          <${About} character=${character} active=${character.id === data.active_character} onPlay=${play} />
          ${groups.some((g) => g.amount > 1 && (g.kinds.length === 0 || g.kinds.includes("weapon"))) && html`
            <p class="muted small">Order matters: your character attacks with the first weapon that is ready.</p>`}
          <div class="groups">
            ${groups.map((group) => html`
              <${Row} key=${group.id} group=${group} selected=${group === row} onSelect=${() => select(group)} ...${shared} />`)}
          </div>
        </section>
        <div class="save-bar">
          ${problems.length > 0 && html`<ul class="error" role="alert">${problems.map((p) => html`<li>${p}</li>`)}</ul>`}
          <div class="row">
            <span class="muted grow" role="status">${changed ? "Unsaved changes" : "All changes saved"}</span>
            <button type="button" class="ghost" disabled=${!changed || saving} onClick=${undo}>Undo</button>
            <button type="button" disabled=${!changed || saving} onClick=${save}>Save</button>
          </div>
        </div>
      </div>
      ${!narrow ? picker : row && html`
        <${Sheet} title=${`Cards for ${row.name}`}>
          <div class="sheet-head">
            <${Row} group=${row} selected=${true} onSelect=${() => {}} ...${shared} />
            <button type="button" onClick=${close}>Done</button>
          </div>
          ${picker}
        <//>`}
    </div>
    ${details && html`<${CardDialog} key=${details.id} card=${details} data=${data} onClose=${() => setDetails(null)} />`}
    ${drag && cards[drag.source.cardId] && html`
      <div class="drag-ghost" style=${`left: ${drag.x}px; top: ${drag.y}px`}>
        <${Card} card=${cards[drag.source.cardId]} rarity=${rarities[cards[drag.source.cardId].rarity]} variant="compact" />
      </div>`}`;
}

function useNarrow() {
  const [narrow, setNarrow] = useState(NARROW.matches);
  useEffect(() => {
    const listener = () => setNarrow(NARROW.matches);
    NARROW.addEventListener("change", listener);
    return () => NARROW.removeEventListener("change", listener);
  }, []);
  return narrow;
}

// Covers the page, which doesn't scroll meanwhile.
function Sheet({ title, children }) {
  useEffect(() => {
    document.body.classList.add("sheet-open");
    return () => document.body.classList.remove("sheet-open");
  }, []);
  return html`<div class="sheet" role="dialog" aria-label=${title}>${children}</div>`;
}

function About({ character, active, onPlay }) {
  const { stats, passive } = character;
  return html`
    <div class="row">
      <h2 class="grow">${character.name}</h2>
      ${active ? html`<span class="badge">Active</span>`
        : html`<button type="button" class="small" onClick=${onPlay}>Play as ${character.name}</button>`}
    </div>
    <p class="muted small">
      ${stats.max_health} health · ${stats.accuracy}% accuracy · ${stats.crit_chance}% crit · acts every ${stats.action_rate}s
      ${passive && html`<br /><b>${passive.name}</b>: ${passive.description}`}
    </p>`;
}

// A slot group: its heading selects it, and so does a click on one of its slots.
function Row({ group, selected, onSelect, rules, draft, cards, rarities, drag, draggable, dropClass, drop, showDetails }) {
  const open = drag && canDropInto(rules, draft, drag.source, group);
  const count = (draft[group.id] || []).length;
  return html`
    <div class=${`group ${selected ? "selected" : ""} ${open ? "can-drop" : ""}`} role="group" aria-label=${group.name}
      style=${`--slots: ${group.amount}`} onClick=${(e) => { if (!e.target.closest("button")) onSelect(); }}>
      <button type="button" class="group-head" aria-pressed=${selected} onClick=${onSelect}>
        <b>${group.name}</b>
        <span class="muted">${usedIn(rules, draft, group)} / ${group.amount}</span>
      </button>
      <div class="cells">
        ${cellsOf(rules, draft, group).map((cell, position) => {
          // `cell` only tells the empty cells apart, for the highlight; the drop ignores it.
          const target = { group: group.id, index: cell.index, cell: position };
          if (cell.cardId === null) {
            return html`<div class=${`cell empty-slot ${dropClass(target)}`} data-drop=${JSON.stringify(target)}>empty</div>`;
          }
          const card = cards[cell.cardId];
          const name = card?.name || cell.cardId;
          const source = { cardId: cell.cardId, group: group.id, index: cell.index };
          const dragged = drag?.source.group === group.id && drag.source.index === cell.index;
          const move = (by) => drop(source, { group: group.id, index: cell.index + by });
          return html`
            <div class=${`cell ${dropClass(target)} ${dragged ? "drag-source" : ""}`} style=${`grid-column: span ${cell.span}`}
              data-drop=${JSON.stringify(target)} ...${draggable(source)}>
              ${card ? html`<${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />`
                : html`<${MissingCard} id=${cell.cardId} />`}
              <div class="cell-buttons">
                ${count > 1 && html`<button type="button" class="ghost" title=${`Move ${name} forward`} aria-label=${`Move ${name} forward`}
                  disabled=${cell.index === 0} onClick=${() => move(-1)}>‹</button>`}
                ${card && html`<button type="button" class="ghost" title=${`Details of ${name}`} aria-label=${`Details of ${name}`}
                  onClick=${() => showDetails(card)}>i</button>`}
                <button type="button" class="ghost remove" title=${`Remove ${name}`} aria-label=${`Remove ${name}`}
                  onClick=${() => drop(source, COLLECTION)}>×</button>
                ${count > 1 && html`<button type="button" class="ghost" title=${`Move ${name} back`} aria-label=${`Move ${name} back`}
                  disabled=${cell.index === count - 1} onClick=${() => move(1)}>›</button>`}
              </div>
            </div>`;
        })}
      </div>
    </div>`;
}

// The cards that can go into the group: first those that fit now, then the others with the reason.
function Picker({ group, data, values, set, rules, draft, cards, rarities, drag, draggable, dropClass, drop, showDetails }) {
  const suitable = data.cards.filter((card) => accepts(group, card));
  const found = filterCards(suitable, values, data.owned).map((card) => ({ card, ...placement(rules, draft, card.id, group) }));
  const fits = found.filter((entry) => entry.reason === null);
  const others = found.filter((entry) => entry.reason !== null);
  const end = { group: group.id, index: null };
  const removing = drag?.source.group != null;

  const tile = ({ card, source, free, reason, replace }) => {
    const movable = reason !== null && !free && applyDrop(rules, draft, source, end) !== null;
    const left = freeCopies(rules, draft, card.id);
    return html`
      <div class=${`tile ${reason ? "unavailable" : ""}`} key=${card.id} role="group" aria-label=${card.name}
        ...${free ? draggable({ cardId: card.id }) : {}}>
        <div class="tile-face" onClick=${() => { if (!reason) drop(source, end); }}>
          <${Card} card=${card} rarity=${rarities[card.rarity]} variant="compact" />
        </div>
        <span class="tile-note small">
          ${reason || html`${card.size > 1 && `Size ${card.size}`}
            ${data.owned[card.id] > 1 && html`<span class="muted">${left} of ${data.owned[card.id]} free</span>`}`}
        </span>
        <div class="tile-buttons">
          ${!reason && html`<button type="button" class="small" onClick=${() => drop(source, end)}>Equip</button>`}
          ${movable && html`<button type="button" class="small" onClick=${() => drop(source, end)}>Move here</button>`}
          ${replace.length > 0 && html`
            <select aria-label=${`Replace with ${card.name}`} value="" onChange=${(e) => {
              const index = Number(e.target.value);
              e.target.value = "";
              drop(source, { group: group.id, index });
            }}>
              <option value="">${free ? "Replace…" : "Swap with…"}</option>
              ${replace.map((index) => html`
                <option value=${index}>${cards[draft[group.id][index]]?.name || draft[group.id][index]}</option>`)}
            </select>`}
          <button type="button" class="small ghost" aria-label=${`Details of ${card.name}`} onClick=${() => showDetails(card)}>Details</button>
        </div>
      </div>`;
  };

  return html`
    <section class=${`card picker ${removing ? "can-drop" : ""} ${removing ? dropClass(COLLECTION) : ""}`}
      aria-label=${`Cards for ${group.name}`} data-drop=${JSON.stringify(COLLECTION)}>
      <div class="row">
        <h2 class="grow">Cards for ${group.name}</h2>
        <span class="muted">${removing ? "Drop here to take the card out"
          : `${group.amount - usedIn(rules, draft, group)} of ${group.amount} free`}</span>
      </div>
      ${suitable.length === 0
        ? html`<p class="muted">You have no cards for this row yet. Open a pack on stream!</p>`
        : html`<${CardFilters} cards=${suitable} rarities=${data.rarities} values=${values} set=${set} />`}
      ${suitable.length > 0 && found.length === 0 && html`<p class="muted">No card matches.</p>`}
      <div class="tiles">${fits.map(tile)}</div>
      ${others.length > 0 && html`
        <h3>Not possible right now</h3>
        <div class="tiles">${others.map(tile)}</div>`}
    </section>`;
}

// Every group of the character, in order, without others: what the server expects.
const normalize = (loadout, character) =>
  Object.fromEntries(character.slots.map((g) => [g.id, loadout[g.id] || []]));
