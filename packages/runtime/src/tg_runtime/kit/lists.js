// Building blocks for lists: a search box, dropdown filters and a table with sortable columns.
// They only show and report; the page filters and sorts, itself or on the server. Keep what
// they report in the address with useQueryState (router.js).

import { html, useEffect, useRef, useState } from "./vendor/htm-preact.js";

const TYPING_MS = 250;

/** A search box that reports what was typed after a short pause. */
export function SearchBox({ value, onSearch, placeholder = "Search", ...rest }) {
  const [text, setText] = useState(value);
  const reported = useRef(value);
  const timer = useRef(null);
  useEffect(() => { // changed from outside, e.g. by the Back button
    if (value !== reported.current) { reported.current = value; setText(value); }
  }, [value]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const type = (event) => {
    const typed = event.target.value;
    setText(typed);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => { reported.current = typed; onSearch(typed); }, TYPING_MS);
  };
  return html`<input type="search" placeholder=${placeholder} aria-label=${placeholder} value=${text} onInput=${type} ...${rest} />`;
}

/** A dropdown; `options` are `[value, text]` pairs. */
export function Choice({ label, value, options, onChange }) {
  return html`
    <select aria-label=${label} title=${label} value=${value} onChange=${(e) => onChange(e.target.value)}>
      ${options.map(([key, text]) => html`<option key=${key} value=${key} selected=${key === value}>${text}</option>`)}
    </select>`;
}

/** The next `sort` after a click on a column's heading. `sort` is a column's key, with a
 * leading "-" for descending order. Numbers start with the highest. */
export function nextSort(sort, { key, numeric = false }) {
  const first = numeric ? `-${key}` : key;
  const second = numeric ? key : `-${key}`;
  return sort === first ? second : first;
}

/** `columns`: `{ key, title, numeric, sortable, cell(row) }`; `rows` need a unique `id`.
 * `sort` / `onSort`: see nextSort. */
export function DataTable({ columns, rows, sort = "", onSort, empty = "Nothing found." }) {
  if (rows.length === 0) return html`<p class="muted">${empty}</p>`;
  const direction = (key) => (sort === key ? "ascending" : sort === `-${key}` ? "descending" : undefined);
  return html`
    <table class="data-table">
      <thead>
        <tr>
          ${columns.map((column) => html`
            <th key=${column.key} scope="col" class=${column.numeric ? "num" : ""} aria-sort=${direction(column.key)}>
              ${onSort && column.sortable !== false
                ? html`<button type="button" class="sort" onClick=${() => onSort(nextSort(sort, column))}>
                    ${column.title}<span aria-hidden="true">${{ ascending: " ▲", descending: " ▼" }[direction(column.key)]}</span>
                  </button>`
                : column.title}
            </th>`)}
        </tr>
      </thead>
      <tbody>
        ${rows.map((row) => html`
          <tr key=${row.id}>
            ${columns.map((column) => html`<td key=${column.key} class=${column.numeric ? "num" : ""}>${column.cell(row)}</td>`)}
          </tr>`)}
      </tbody>
    </table>`;
}
