// Inputs the cards feature's admin tools share.

import { html, useState } from "/static/player.js";

const parseNumber = (text) => (text === "" ? null : Number(text));

// A number box that keeps the text as typed: writing the parsed number back on every keystroke
// would drop a trailing "." (typing 1.5 gave 15). Shows the card's value again when it changes
// from outside, e.g. after Discard.
export function NumberField({ value, onChange, step = "any", ...rest }) {
  const [text, setText] = useState(value == null ? "" : String(value));
  const shown = parseNumber(text) === (value ?? null) ? text : value == null ? "" : String(value);
  const input = (e) => {
    setText(e.target.value);
    onChange(parseNumber(e.target.value));
  };
  return html`<input type="number" step=${step} value=${shown} onInput=${input} ...${rest} />`;
}
