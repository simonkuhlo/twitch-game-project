// The dispatcher: which component edits which schema shape, and the labelled field row.
//
// Every control is a controlled component: ({ schema, value, onChange, path, disabled }).
// `schema` is already dereferenced, `path` is where the value sits in the form's value
// (["obs", "port"], ["cards", 3, "name"]), `disabled` is set for locked values.
//
// A shape is { name, matches(schema, defs), component, wide?(schema, defs) }. The first shape
// in shapes() whose matches() is true edits the value; anything unmatched gets the JSON box.
// Supporting a new kind of schema = one component and one entry here.

import { html, useContext, createContext } from "../vendor/htm-preact.js";
import { blank, deref, pathKey } from "./schema.js";
import { CHECKBOX, CHOICE, CONSTANT, JSON_BOX, NUMBER, TEXT } from "./scalars.js";
import { LIST, OBJECT, TABLE } from "./containers.js";
import { OPTIONAL, TAGGED, UNION_AS_JSON } from "./unions.js";

// A function, not a constant: the shape modules import this one too, so with a constant the
// order in which the browser loads them would matter.
export function shapes() {
  return [OPTIONAL, TAGGED, UNION_AS_JSON, CHOICE, CONSTANT, CHECKBOX, NUMBER, TEXT, LIST, OBJECT, TABLE];
}

// Shared by every control of one form (see SchemaForm in form.js):
// { defs, lockOf(path), isSecret(path), register(path), errorsAt(path), hasErrorsWithin(path) }
export const FormContext = createContext(null);

export function useForm() {
  return useContext(FormContext);
}

export function shapeOf(schema, defs) {
  return shapes().find((shape) => shape.matches(schema, defs)) || JSON_BOX;
}

export function isWide(schema, defs) {
  const resolved = deref(schema, defs);
  return shapeOf(resolved, defs).wide?.(resolved, defs) ?? false;
}

export function Control({ schema, value, onChange, path }) {
  const form = useForm();
  const resolved = deref(schema, form.defs);
  const Shape = shapeOf(resolved, form.defs).component;
  return html`<${Shape}
    schema=${resolved}
    value=${value === undefined ? blank(resolved, form.defs) : value}
    onChange=${onChange}
    path=${path}
    disabled=${form.lockOf(path) !== null} />`;
}

// Error messages the server placed at `path`, under the control.
export function FieldErrors({ path }) {
  const messages = useForm().errorsAt(path);
  return messages.map((message) => html`<div class="field-error">${message}</div>`);
}

// A labelled row: key, help text and lock on the left, the control on the right (below it
// for tables, lists of objects and nested objects).
export function Field({ name, schema, value, onChange, path, help, children }) {
  const form = useForm();
  form.register(path);
  const resolved = deref(schema, form.defs);
  const lock = form.lockOf(path);
  const text = help ?? resolved.description ?? schema.description;
  const invalid = form.errorsAt(path).length > 0;
  const classes = ["field", isWide(resolved, form.defs) && !children ? "wide" : "", invalid ? "invalid" : ""];
  return html`
    <div class=${classes.filter(Boolean).join(" ")} data-path=${pathKey(path)}>
      <div class="label">
        <code>${name}</code>
        ${text && html`<div class="help">${text}</div>`}
        ${lock && html`<div class="badge">${lock}</div>`}
      </div>
      <div class="control">
        ${children ?? html`<${Control} schema=${schema} value=${value} onChange=${onChange} path=${path} />`}
        <${FieldErrors} path=${path} />
      </div>
    </div>`;
}
