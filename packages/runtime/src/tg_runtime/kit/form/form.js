// An editing form generated from a JSON schema, as Pydantic's model_json_schema() writes it.
// Nothing here knows about specific settings: a new feature's settings model just works.
//
//   import { SchemaForm, firstUnreadable } from "/static/common/form/form.js";
//
//   <${SchemaForm} schema=${schema} value=${value} onChange=${setValue}
//     overrides=${[{ path, source }]} secrets=${[path]} errors=${[{ path, message }]} />
//
// It is a controlled component: it shows `value` and reports every edit as a new value
// through onChange; the caller keeps it (and decides what "changed" means by comparing).
// Values set elsewhere (`overrides`, e.g. a .local.toml file) and `secrets` are read-only.
// `errors` (from a refused save) are shown at the field they belong to.
// A field that can't be read (invalid JSON in a text box) holds an `Unreadable`; check with
// firstUnreadable(value) before sending the value anywhere.
//
// Supported: objects, tables (dicts), lists, strings, numbers, booleans, enums/Literals,
// constants, optional values (X | None) and tagged unions. Anything else is a JSON text box.
// See control.js for how a schema picks its control, and how to add one.

import { html, useLayoutEffect, useMemo, useRef, useState } from "../vendor/htm-preact.js";
import { loadStyles } from "../components.js";
import { Control, FormContext } from "./control.js";
import { pathKey, startsWith } from "./schema.js";

export { Unreadable, blank, firstUnreadable } from "./schema.js";
export { shapes } from "./control.js";

loadStyles(new URL("./form.css", import.meta.url).pathname);

export function SchemaForm({ schema, value, onChange, overrides = [], secrets = [], errors = [] }) {
  const known = useRef(new Set()); // paths of the fields shown, to place errors on
  const [placed, setPlaced] = useState([]);
  useLayoutEffect(() => setPlaced(placeErrors(errors, known.current)), [errors]);

  const form = useMemo(() => ({
    defs: schema.$defs || {},
    lockOf(path) {
      const override = overrides.find((o) => startsWith(path, o.path));
      if (override) return `Set in ${override.source}`;
      if (secrets.some((s) => startsWith(path, s))) return "Secret: edit it in the .local.toml file";
      return null;
    },
    isSecret: (path) => secrets.some((s) => startsWith(path, s)),
    register: (path) => known.current.add(pathKey(path)),
    errorsAt(path) {
      const key = pathKey(path);
      return placed.filter((p) => pathKey(p.path) === key).map((p) => p.message);
    },
    hasErrorsWithin: (path) => placed.some((p) => startsWith(p.path, path)),
  }), [schema, overrides, secrets, placed]);

  return html`
    <${FormContext.Provider} value=${form}>
      <div class="schema-form">
        <${Control} schema=${schema} value=${value} onChange=${onChange} path=${[]} />
      </div>
    <//>`;
}

// Each error goes to the deepest field it is about. Pydantic error paths may contain a union
// tag (…, 0, "channel_points", "cost"), so each path is also tried with one part left out.
function placeErrors(errors, known) {
  const placed = [];
  for (const { path, message } of errors) {
    const candidates = [path, ...path.map((_, i) => path.filter((__, j) => j !== i))];
    let best = null;
    for (const candidate of candidates) {
      for (let n = candidate.length; n >= 1 && (!best || n > best.length); n--) {
        const prefix = candidate.slice(0, n);
        if (known.has(pathKey(prefix))) { best = prefix; break; }
      }
    }
    if (best) placed.push({ path: best, message });
  }
  return placed;
}
