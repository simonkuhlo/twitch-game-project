// The fighters of the Balancing and Simulators admin pages: a character and its loadout, edited
// as slots, or a player's active loadout. Nobody needs to own the cards.
//
// A fighter is { name, character, loadout }, the loadout by slot group like everywhere else.

import { html, useMemo, useRef, useState, useEffect, api, ActionButton, loadStyles } from "/static/player.js";
import { refit } from "./loadout.js";
import { DragGhost, Picker, SlotRow, useLoadoutDrag } from "./slots.js";
import { CardDialog } from "./tabs/details.js";
import { FILTERS } from "./tabs/filters.js";

loadStyles("/f/cards/card.css");
loadStyles("/f/cards/slots.css");

const byId = (list) => Object.fromEntries(list.map((entry) => [entry.id, entry]));
const characterOf = (catalog, id) => catalog.characters.find((c) => c.id === id) || catalog.characters[0];

export const emptyFighter = (catalog) => ({ character: catalog.characters[0].id, loadout: {} });

/** A fighter from an earlier visit, without what is gone since then. Before loadouts were kept by
 * slot group, it had a list of `cards`. */
export function restoreFighter(catalog, saved) {
  const character = characterOf(catalog, saved.character);
  const loadout = refit({ groups: character.slots, cards: byId(catalog.cards) }, saved.loadout || { "": saved.cards });
  return { name: String(saved.name), character: character.id, loadout };
}

/** The slot group whose cards are shown: one on the whole page, below its fighter.
 * `pickerOf(key)` are the props for the fighter with that key. */
export function useOpenPicker() {
  const [open, setOpen] = useState(null); // { key, group }
  return {
    close: () => setOpen(null),
    pickerOf: (key) => ({
      openGroup: open?.key === key ? open.group : null,
      onOpen: (group) => setOpen(group === null ? null : { key, group }),
    }),
  };
}

/** `label`: what to call a fighter without a name of its own (a boss is called like its card). */
export function ContenderEditor({ contender, label, catalog, openGroup, onOpen, onChange, onRandomize, onCopy, onRemove }) {
  const cards = useMemo(() => byId(catalog.cards), [catalog]);
  const rarities = useMemo(() => Object.fromEntries(catalog.rarities.map((r) => [r.key, r])), [catalog]);
  const character = characterOf(catalog, contender.character);
  const rules = { groups: character.slots, cards };
  const draft = contender.loadout;
  const root = useRef(null);
  const [details, setDetails] = useState(null);
  const shared = {
    rules, draft, cards, rarities,
    ...useLoadoutDrag(rules, draft, (loadout) => onChange({ loadout }), root),
  };
  const group = character.slots.find((g) => g.id === openGroup);
  const play = (id) => onChange({
    character: id, loadout: refit({ groups: characterOf(catalog, id).slots, cards }, draft),
  });
  return html`
    <div class="contender" ref=${root} role="group" aria-label=${label || contender.name}>
      <div class="row">
        ${!label && html`<input aria-label="Name" value=${contender.name} onInput=${(e) => onChange({ name: e.target.value })} />`}
        <select aria-label="Character" value=${character.id} onChange=${(e) => play(e.target.value)}>
          ${catalog.characters.map((c) => html`<option value=${c.id}>${c.name}</option>`)}
        </select>
        <span class="grow"></span>
        ${onRandomize && html`<${ActionButton} class="small ghost" title="Another character with other cards" action=${onRandomize}>Randomize<//>`}
        ${onCopy && html`<button class="small ghost" onClick=${onCopy}>Copy</button>`}
        ${onRemove && html`<button class="small ghost" onClick=${onRemove}>Remove</button>`}
      </div>
      <div class="groups">
        ${character.slots.map((g) => html`
          <${SlotRow} key=${g.id} group=${g} selected=${g === group}
            onSelect=${() => onOpen(g === group ? null : g.id)} ...${shared} />`)}
      </div>
      ${group && html`
        <${FighterPicker} key=${group.id} group=${group} catalog=${catalog} onClose=${() => onOpen(null)}
          showDetails=${setDetails} ...${shared} />`}
      ${details && html`
        <${CardDialog} key=${details.id} card=${details} data=${{ rarities: catalog.rarities }} onClose=${() => setDetails(null)} />`}
      <${DragGhost} drag=${shared.drag} cards=${cards} rarities=${rarities} />
    </div>`;
}

// The filters start anew with every slot group.
function FighterPicker({ catalog, ...rest }) {
  const [values, setValues] = useState(FILTERS);
  return html`
    <${Picker} data=${{ cards: catalog.cards, rarities: catalog.rarities }} values=${values}
      set=${(change) => setValues((now) => ({ ...now, ...change }))} empty="The game has no cards for these slots." ...${rest} />`;
}

// Adds a player's active character with its current loadout.
export function PlayerImport({ onImport, label = "Add a player's loadout..." }) {
  const [query, setQuery] = useState("");
  const [found, setFound] = useState([]);
  useEffect(() => {
    if (!query.trim()) { setFound([]); return undefined; }
    const timer = setTimeout(() => {
      api("GET", `/api/admin/players?q=${encodeURIComponent(query.trim())}&limit=8`).then((list) => setFound(list.players)).catch(() => setFound([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);
  const pick = async (player) => {
    const data = await api("GET", `/f/cards/api/admin/players/${encodeURIComponent(player.id)}`);
    const character = data.characters.find((c) => c.id === data.active_character);
    onImport({ name: player.display_name, character: character.id, loadout: character.loadout });
    setQuery("");
  };
  return html`
    <span class="player-import">
      <input type="search" placeholder=${label} value=${query} onInput=${(e) => setQuery(e.target.value)} />
      ${found.length > 0 && html`
        <span class="found">
          ${found.map((p) => html`<${ActionButton} class="small ghost" action=${() => pick(p)}>${p.display_name}<//>`)}
        </span>`}
    </span>`;
}
