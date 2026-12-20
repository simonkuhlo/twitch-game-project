// Values made of other values: objects (models), tables (dict[str, X]) and lists.

import { html, useRef, useState } from "../vendor/htm-preact.js";
import { blank, deref, itemLabel, pathKey, variantsOf } from "./schema.js";
import { Control, Field, FieldErrors, useForm } from "./control.js";

let nextId = 0;
const newId = () => ++nextId;

// Buttons inside <summary> would also open or close the item; they shouldn't.
const quiet = (action) => (e) => { e.preventDefault(); action(); };

// A model: one field per property. `before` is shown above the fields (the tag of a union).
export function ObjectFields({ schema, value, onChange, path, before }) {
  const current = value && typeof value === "object" && !Array.isArray(value) ? value : {};
  return html`
    <div class=${path.length ? "nested" : ""}>
      ${before}
      ${Object.entries(schema.properties).map(([name, prop]) => html`
        <${Field} key=${name} name=${name} schema=${prop} value=${current[name]}
          path=${[...path, name]} onChange=${(next) => onChange({ ...current, [name]: next })} />`)}
    </div>`;
}

// dict[str, X]: entries with an editable key, plus "add". The rows are this control's own
// state (keys may be empty or doubled while typing); the value it reports is built from them.
function Table({ schema, value, onChange, path, disabled }) {
  const form = useForm();
  const valueSchema = schema.additionalProperties;
  const [rows, setRows] = useState(() =>
    Object.entries(value || {}).map(([key, entry]) => ({ id: newId(), key, value: entry })));
  const [open] = useState(() => Object.keys(value || {}).length <= 3);
  const [newKey, setNewKey] = useState("");
  const update = (next) => {
    setRows(next);
    onChange(Object.fromEntries(next.map((row) => [row.key.trim(), row.value])));
  };
  const change = (id, patch) => update(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  const add = () => {
    const key = newKey.trim();
    if (!key || rows.some((row) => row.key.trim() === key)) return;
    update([...rows, { id: newId(), key, value: blank(valueSchema, form.defs) }]);
    setNewKey("");
  };
  return html`
    <div class="nested">
      ${rows.map((row) => {
        const rowPath = [...path, row.key];
        form.register(rowPath);
        return html`
          <details key=${row.id} class="item" open=${open || form.hasErrorsWithin(rowPath)}
            data-path=${pathKey(rowPath)}>
            <summary>
              <span class="grow"><input type="text" class="mono" value=${row.key} disabled=${disabled}
                onInput=${(e) => change(row.id, { key: e.target.value })} /></span>
              <button class="small" disabled=${disabled}
                onClick=${quiet(() => update(rows.filter((r) => r.id !== row.id)))}>Remove</button>
            </summary>
            <div class="body">
              <${FieldErrors} path=${rowPath} />
              <${Control} schema=${valueSchema} value=${row.value} path=${rowPath}
                onChange=${(next) => change(row.id, { value: next })} />
            </div>
          </details>`;
      })}
      <div class="adder">
        <input type="text" class="mono" placeholder="new key" disabled=${disabled} value=${newKey}
          onInput=${(e) => setNewKey(e.target.value)} />
        <button class="small" disabled=${disabled} onClick=${add}>Add</button>
      </div>
    </div>`;
}

// Lists. Lists of objects show each item collapsed under its name (live while typing), with
// a toolbar once they get long: a filter (matches any value in the item), expand or collapse
// all, and per item move, duplicate and remove.
function List({ schema, value, onChange, path, disabled }) {
  const form = useForm();
  const itemSchema = schema.items || {};
  const items = Array.isArray(value) ? value : [];
  const complex = isComplex(itemSchema, form.defs);
  // Stable keys for the items, kept in step with every change made here.
  const ids = useRef(null);
  if (ids.current === null || ids.current.length !== items.length) ids.current = items.map(newId);
  const [defaultOpen] = useState(() => items.length <= 3);
  const [opened, setOpened] = useState({}); // id → open, once toggled
  const [query, setQuery] = useState("");

  const commit = (nextItems, nextIds) => {
    ids.current = nextIds;
    onChange(nextItems);
  };
  const move = (i, step) => {
    const j = i + step;
    if (j < 0 || j >= items.length) return;
    const nextItems = [...items];
    const nextIds = [...ids.current];
    [nextItems[i], nextItems[j]] = [nextItems[j], nextItems[i]];
    [nextIds[i], nextIds[j]] = [nextIds[j], nextIds[i]];
    commit(nextItems, nextIds);
  };
  const remove = (i) => commit(items.filter((_, k) => k !== i), ids.current.filter((_, k) => k !== i));
  const insert = (i, item) => {
    const id = newId();
    commit([...items.slice(0, i), item, ...items.slice(i)], [...ids.current.slice(0, i), id, ...ids.current.slice(i)]);
    setOpened({ ...opened, [id]: true });
  };
  const add = () => {
    setQuery("");
    insert(items.length, blank(itemSchema, form.defs));
  };
  const setItem = (i, next) => onChange(items.map((item, k) => (k === i ? next : item)));

  const needle = query.trim().toLowerCase();
  const matches = (item) => !needle || JSON.stringify(item).toLowerCase().includes(needle);
  const visible = items.filter(matches).length;
  const openAll = (open) => setOpened(Object.fromEntries(
    ids.current.filter((_, i) => matches(items[i])).map((id) => [id, open])));

  const moves = (i) => html`
    <button class="small" disabled=${disabled} title="Move up" onClick=${quiet(() => move(i, -1))}>↑</button>
    <button class="small" disabled=${disabled} title="Move down" onClick=${quiet(() => move(i, 1))}>↓</button>`;

  return html`
    <div class=${complex ? "nested" : ""}>
      ${complex && items.length >= 6 && html`
        <div class="list-toolbar">
          <input type="search" class="filter" placeholder="Filter…" value=${query}
            onInput=${(e) => setQuery(e.target.value)} />
          <span class="muted">${needle ? `${visible} of ${items.length} shown` : `${items.length} items`}</span>
          <button class="small" onClick=${() => openAll(true)}>Expand all</button>
          <button class="small" onClick=${() => openAll(false)}>Collapse all</button>
        </div>`}
      ${items.map((item, i) => {
        // Paths follow positions, so errors land on the right item after reordering.
        const itemPath = [...path, i];
        const id = ids.current[i];
        form.register(itemPath);
        const control = html`<${Control} schema=${itemSchema} value=${item} path=${itemPath}
          onChange=${(next) => setItem(i, next)} />`;
        if (!complex) {
          return html`
            <div key=${id} class="row" hidden=${!matches(item)} data-path=${pathKey(itemPath)}>
              <div class="grow">${control}<${FieldErrors} path=${itemPath} /></div>
              ${moves(i)}
              <button class="small" disabled=${disabled} onClick=${() => remove(i)}>Remove</button>
            </div>`;
        }
        const open = form.hasErrorsWithin(itemPath) || (opened[id] ?? defaultOpen);
        return html`
          <details key=${id} class="item" open=${open} hidden=${!matches(item)} data-path=${pathKey(itemPath)}
            onToggle=${(e) => { if (e.target.open !== open) setOpened({ ...opened, [id]: e.target.open }); }}>
            <summary>
              <span class="grow mono">${itemLabel(item, i)}</span>
              ${moves(i)}
              <button class="small" disabled=${disabled} title="Add a copy below"
                onClick=${quiet(() => insert(i + 1, structuredClone(item)))}>Duplicate</button>
              <button class="small" disabled=${disabled} onClick=${quiet(() => remove(i))}>Remove</button>
            </summary>
            <div class="body"><${FieldErrors} path=${itemPath} />${control}</div>
          </details>`;
      })}
      <div class="adder"><button class="small" disabled=${disabled} onClick=${add}>Add</button></div>
    </div>`;
}

function isComplex(itemSchema, defs) {
  const resolved = deref(itemSchema, defs);
  return resolved.type === "object" || variantsOf(resolved, defs).length > 1;
}

export const OBJECT = {
  name: "object",
  matches: (s) => s.type === "object" && Boolean(s.properties),
  component: ObjectFields,
  wide: () => true,
};

export const TABLE = {
  name: "table",
  matches: (s) => s.type === "object" && typeof s.additionalProperties === "object",
  component: Table,
  wide: () => true,
};

export const LIST = {
  name: "list",
  matches: (s) => s.type === "array",
  component: List,
  wide: (s, defs) => isComplex(s.items || {}, defs),
};
