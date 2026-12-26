// The Loadout tab: one character's slots, and a picker with the cards for the selected row.
//
// On a wide screen both are side by side and the slots stay in place while the cards scroll.
// On a narrow one the page shows the slots, and selecting a row opens the picker over them.
//
// The slots and the picker are in ../slots.js, shared with the admin area. The server checks
// every rule again when saving. Until then all changes are a draft, so that no duel is fought
// with a half-finished loadout.

import {
  html, useEffect, useMemo, useRef, useState, api, navigate, useLeaveGuard, useLocation, useQueryState,
} from "/static/player.js";
import { copy, usedIn } from "../loadout.js";
import { DragGhost, Picker, SlotRow, useLoadoutDrag } from "../slots.js";
import { CardDialog } from "./details.js";
import { FILTERS, NO_FILTERS } from "./filters.js";

const API = "/f/cards/api";
const NARROW = window.matchMedia("(max-width: 900px)"); // the same width as in cards.css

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
  const { drag, draggable, drop, dropClass } = useLoadoutDrag(rules, draft, setDraft);

  const save = async () => {
    setSaving(true);
    try {
      const next = await api("PUT", `${API}/loadout/${encodeURIComponent(character.id)}`, { slots: normalize(draft, character) });
      setData(next);
      setDraft(copy(next.loadouts[character.id]));
      setProblems([]);
    } catch (e) {
      setProblems(problemsOf(e));
      // Cards may be gone since the page was loaded (a consumable used up in a duel).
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
    <${Picker} key=${row.id} group=${row} data=${data} values=${values} set=${set}
      empty="You have no cards for this row yet. Open a pack on stream!" ...${shared} />`;
  return html`
    <div class="editor">
      <div class="slots-pane">
        <section class="card">
          <${About} character=${character} active=${character.id === data.active_character} onPlay=${play} />
          ${groups.some((g) => g.amount > 1 && (g.kinds.length === 0 || g.kinds.some((kind) => kind === "weapon" || kind === "action"))) && html`
            <p class="muted small">Order matters: your character uses the first weapon or action card that is ready, from left to right.</p>`}
          <div class="groups">
            ${groups.map((group) => html`
              <${SlotRow} key=${group.id} group=${group} selected=${group === row} onSelect=${() => select(group)} ...${shared} />`)}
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
            <${SlotRow} group=${row} selected=${true} onSelect=${() => {}} ...${shared} />
            <button type="button" onClick=${close}>Done</button>
          </div>
          ${picker}
        <//>`}
    </div>
    ${details && html`<${CardDialog} key=${details.id} card=${details} data=${data} onClose=${() => setDetails(null)} />`}
    <${DragGhost} drag=${drag} cards=${cards} rarities=${rarities} />`;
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
    <dl class="character-stats">
      ${[
        ["Health", stats.max_health],
        ["Accuracy", `${stats.accuracy}%`],
        ["Crit chance", `${stats.crit_chance}%`],
        ["Acts every", `${stats.action_rate}s`],
      ].map(([label, value]) => html`<div><dt>${label}</dt><dd>${value}</dd></div>`)}
    </dl>
    ${passive && html`<p class="muted small"><b>${passive.name}</b>: ${passive.description}</p>`}`;
}

// Every group of the character, in order, without others: what the server expects.
const normalize = (loadout, character) =>
  Object.fromEntries(character.slots.map((g) => [g.id, loadout[g.id] || []]));
