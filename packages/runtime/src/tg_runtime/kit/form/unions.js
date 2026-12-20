// Unions: optional values (X | None) and tagged unions of objects (Pydantic discriminators).
// Other unions fall back to the JSON box.

import { html, useRef } from "../vendor/htm-preact.js";
import { blank, deref, nonNullVariants, pathKey, tagChoices, tagOf, variantsOf } from "./schema.js";
import { Control, FieldErrors, isWide, useForm } from "./control.js";
import { ObjectFields } from "./containers.js";
import { JsonBox } from "./scalars.js";

// X | None: a checkbox switches between "not set" (null) and a value.
function Optional({ schema, value, onChange, path, disabled }) {
  const form = useForm();
  const [inner] = nonNullVariants(schema, form.defs);
  const last = useRef(value ?? blank(inner, form.defs)); // what "set" brings back
  if (value !== null) last.current = value;
  const toggle = (e) => onChange(e.target.checked ? last.current : null);
  return html`
    <div>
      <label class="muted"><input type="checkbox" checked=${value !== null} disabled=${disabled}
        onChange=${toggle} /> set</label>
      ${value !== null && html`<${Control} schema=${inner} value=${value} onChange=${onChange} path=${path} />`}
    </div>`;
}

// A union of objects told apart by one field: a select for that field, then the chosen
// variant's other fields. Switching keeps the values both variants share (id, name, ...).
function Tagged({ schema, value, onChange, path, disabled }) {
  const form = useForm();
  const variants = nonNullVariants(schema, form.defs);
  const tag = tagOf(schema, variants);
  const choices = tagChoices(schema, variants, tag, form.defs);
  const current = value && typeof value === "object" ? value : {};
  const choiceFor = (t) => choices.find((c) => c.value === t) || choices[0];
  const choice = choiceFor(current[tag]);
  const { [tag]: tagSchema = {}, ...others } = choice.variant.properties || {};

  const switchTo = (e) => {
    const next = choiceFor(e.target.value);
    const kept = Object.fromEntries(Object.keys(next.variant.properties || {})
      .filter((name) => name !== tag && name in current)
      .map((name) => [name, current[name]]));
    onChange({ [tag]: next.value, ...kept });
  };
  const tagPath = [...path, tag];
  form.register(tagPath);
  const help = deref(tagSchema, form.defs).description;
  const tagRow = html`
    <div class=${form.errorsAt(tagPath).length ? "field invalid" : "field"} data-path=${pathKey(tagPath)}>
      <div class="label"><code>${tag}</code>${help && html`<div class="help">${help}</div>`}</div>
      <div class="control">
        <select disabled=${disabled} value=${String(choice.value)} onChange=${switchTo}>
          ${choices.map((c) => html`<option value=${c.value}>${String(c.value)}</option>`)}
        </select>
        <${FieldErrors} path=${tagPath} />
      </div>
    </div>`;
  return html`<${ObjectFields}
    schema=${{ ...choice.variant, properties: others }}
    value=${current}
    onChange=${(next) => onChange({ ...next, [tag]: choice.value })}
    path=${path}
    before=${tagRow} />`;
}

const others = (s, defs) => nonNullVariants(s, defs);

export const OPTIONAL = {
  name: "optional",
  matches: (s, defs) => variantsOf(s, defs).length > 0 && others(s, defs).length === 1,
  component: Optional,
  wide: (s, defs) => isWide(others(s, defs)[0], defs),
};

export const TAGGED = {
  name: "tagged union",
  matches: (s, defs) => {
    const variants = others(s, defs);
    return variants.length > 1 && tagOf(s, variants) !== null;
  },
  component: Tagged,
  wide: () => true,
};

export const UNION_AS_JSON = {
  name: "other union",
  matches: (s, defs) => variantsOf(s, defs).length > 0,
  component: JsonBox,
};
