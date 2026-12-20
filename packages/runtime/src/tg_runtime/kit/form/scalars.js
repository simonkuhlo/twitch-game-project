// Controls for single values: checkbox, number, text, choice, constant, and the JSON box
// for everything the form doesn't know.

import { html, useState } from "../vendor/htm-preact.js";
import { Unreadable } from "./schema.js";
import { useForm } from "./control.js";

function Checkbox({ value, onChange, disabled }) {
  return html`<label><input type="checkbox" checked=${Boolean(value)} disabled=${disabled}
    onChange=${(e) => onChange(e.target.checked)} /></label>`;
}

function NumberInput({ schema, value, onChange, disabled }) {
  // The text as typed, so "1." or "-" don't jump while typing.
  const [text, setText] = useState(value == null ? "" : String(value));
  const input = (e) => {
    const typed = e.target.value;
    setText(typed);
    // Unparseable input goes to the server as typed, so validation names the field.
    onChange(typed === "" ? null : Number.isNaN(Number(typed)) ? typed : Number(typed));
  };
  return html`<input type="number" value=${text} disabled=${disabled} onInput=${input}
    step=${schema.type === "integer" ? "1" : "any"}
    min=${schema.minimum ?? schema.exclusiveMinimum} max=${schema.maximum ?? schema.exclusiveMaximum} />`;
}

function TextInput({ schema, value, onChange, path, disabled }) {
  const secret = useForm().isSecret(path);
  // Decided once, so the box doesn't change (and lose focus) while typing.
  const [long] = useState(typeof value === "string" && (value.includes("\n") || value.length > 70));
  const input = (e) => onChange(e.target.value);
  return long
    ? html`<textarea rows="3" disabled=${disabled} value=${value ?? ""} onInput=${input} />`
    : html`<input type=${secret ? "password" : "text"} value=${value ?? ""} disabled=${disabled}
        maxLength=${schema.maxLength} onInput=${input} />`;
}

function Choice({ schema, value, onChange, disabled }) {
  return html`
    <select disabled=${disabled} value=${JSON.stringify(value)}
      onChange=${(e) => onChange(JSON.parse(e.target.value))}>
      ${schema.enum.map((option) => html`<option value=${JSON.stringify(option)}>${String(option)}</option>`)}
    </select>`;
}

function Constant({ schema }) {
  return html`<code class="muted">${String(schema.const)}</code>`;
}

export function JsonBox({ value, onChange, disabled }) {
  const [text, setText] = useState(() =>
    value instanceof Unreadable ? value.text : JSON.stringify(value, null, 2));
  const input = (e) => {
    const typed = e.target.value;
    setText(typed);
    try {
      onChange(JSON.parse(typed));
    } catch {
      onChange(new Unreadable(typed, `Not valid JSON: ${typed.slice(0, 40)}…`));
    }
  };
  return html`<textarea rows="4" disabled=${disabled} value=${text} onInput=${input} />`;
}

const isNumber = (s) => s.type === "integer" || s.type === "number";

export const CHECKBOX = { name: "checkbox", matches: (s) => s.type === "boolean", component: Checkbox };
export const NUMBER = { name: "number", matches: isNumber, component: NumberInput };
export const TEXT = { name: "text", matches: (s) => s.type === "string", component: TextInput };
export const CHOICE = { name: "choice", matches: (s) => Array.isArray(s.enum), component: Choice };
export const CONSTANT = { name: "constant", matches: (s) => "const" in s, component: Constant };
export const JSON_BOX = { name: "json", matches: () => true, component: JsonBox };
