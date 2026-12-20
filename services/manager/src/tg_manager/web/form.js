// Builds an editing form from a JSON schema (as Pydantic's model_json_schema() produces it).
//
// Every control is an object { el, get }: `el` is its DOM element, `get()` returns the
// current value. Composite controls (objects, lists, tables) call get() on their children.
// Nothing here knows about specific settings: a new feature's settings model just works.
//
// Supported: objects with properties, tables (dicts: additionalProperties), lists, strings,
// numbers, booleans, enums/Literals, optional values (anyOf with null) and tagged unions
// (oneOf with a discriminator). Anything else falls back to a JSON text box.

"use strict";

const SchemaForm = (() => {
  function h(tag, attrs = {}, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (value === undefined || value === null || value === false) continue;
      if (key === "class") el.className = value;
      else if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else if (key in el && typeof value !== "string") el[key] = value;
      else el.setAttribute(key, value === true ? "" : value);
    }
    el.append(...children.filter((c) => c !== null && c !== undefined));
    return el;
  }

  const pathKey = (path) => JSON.stringify(path);
  const startsWith = (path, prefix) =>
    prefix.length <= path.length && prefix.every((part, i) => part === path[i]);

  // Follow "$ref": "#/$defs/Name", keeping sibling keys such as "default" or "description".
  function deref(schema, ctx) {
    if (!schema || !schema.$ref) return schema || {};
    const { $ref, ...rest } = schema;
    const target = ctx.defs[$ref.split("/").pop()] || {};
    return deref({ ...target, ...rest }, ctx);
  }

  function variantsOf(schema, ctx) {
    return (schema.anyOf || schema.oneOf || []).map((s) => deref(s, ctx));
  }

  // A sensible starting value for a newly added list item or table entry.
  function blank(schema, ctx) {
    schema = deref(schema, ctx);
    if ("default" in schema) return structuredClone(schema.default);
    if ("const" in schema) return schema.const;
    if (schema.enum) return schema.enum[0];
    const variants = variantsOf(schema, ctx);
    if (variants.length) {
      if (variants.some((v) => v.type === "null")) return null;
      return blank(variants[0], ctx);
    }
    switch (schema.type) {
      case "object": {
        const value = {};
        for (const [name, prop] of Object.entries(schema.properties || {})) {
          if ((schema.required || []).includes(name)) value[name] = blank(prop, ctx);
        }
        return value;
      }
      case "array": return [];
      case "string": return "";
      case "boolean": return false;
      case "integer": case "number": return 0;
      default: return null;
    }
  }

  // --- entry point ----------------------------------------------------------

  // view: the section as the server sends it (schema, value, overrides, secrets).
  // Returns { el, get, showErrors(errors), fieldCount }.
  function build(view) {
    const ctx = {
      defs: view.schema.$defs || {},
      overrides: view.overrides.map((o) => ({ path: o.path, source: o.source })),
      secrets: view.secrets,
      fields: new Map(), // pathKey → field wrapper, for showing errors
    };
    const root = control(view.schema, view.value, [], ctx);
    return {
      el: root.el,
      get: root.get,
      showErrors(errors) { showErrors(errors, ctx); },
    };
  }

  function showErrors(errors, ctx) {
    for (const el of ctx.fields.values()) {
      el.classList.remove("invalid");
      el.querySelectorAll(":scope > .control > .field-error, :scope > .body > .field-error")
        .forEach((e) => e.remove());
    }
    for (const { path, message } of errors) {
      // Pydantic error paths may contain a union tag (…, 0, "channel_points", "cost"), so
      // also try each path with one part left out. The longest known path gets the error.
      const candidates = [path, ...path.map((_, i) => path.filter((__, j) => j !== i))];
      let best = null;
      for (const candidate of candidates) {
        for (let n = candidate.length; n >= 1 && (!best || n > best.n); n--) {
          const el = ctx.fields.get(pathKey(candidate.slice(0, n)));
          if (el) { best = { el, n }; break; }
        }
      }
      if (!best) continue;
      best.el.classList.add("invalid");
      best.el.querySelector(":scope > .control, :scope > .body")
        ?.append(h("div", { class: "field-error" }, message));
      for (let d = best.el.closest("details"); d; d = d.parentElement.closest("details")) d.open = true;
    }
  }

  function lockOf(path, ctx) {
    const override = ctx.overrides.find((o) => startsWith(path, o.path));
    if (override) return `Set in ${override.source}`;
    if (ctx.secrets.some((s) => startsWith(path, s))) return "Secret: edit it in the .local.toml file";
    return null;
  }

  // A labelled row: key and help text on the left, the control on the right.
  function field(name, schema, value, path, ctx) {
    const resolved = deref(schema, ctx);
    const lock = lockOf(path, ctx);
    const inner = control(schema, value, path, ctx);
    const help = resolved.description || schema.description;
    // Tables, lists of objects and nested objects get the full width below their label.
    const wide = inner.el.classList.contains("nested") || inner.el.querySelector(".nested, details");
    const el = h(
      "div", { class: wide ? "field wide" : "field" },
      h("div", { class: "label" },
        h("code", {}, name),
        help ? h("div", { class: "help" }, help) : null,
        lock ? h("div", { class: "badge" }, lock) : null),
      h("div", { class: "control" }, inner.el),
    );
    ctx.fields.set(pathKey(path), el);
    return { el, get: inner.get };
  }

  // --- controls -------------------------------------------------------------

  function control(schema, value, path, ctx) {
    schema = deref(schema, ctx);
    const disabled = lockOf(path, ctx) !== null;
    if (value === undefined) value = blank(schema, ctx);

    const variants = variantsOf(schema, ctx);
    if (variants.length) {
      const others = variants.filter((v) => v.type !== "null");
      if (others.length === 1) return optional(others[0], value, path, ctx, disabled);
      const tag = schema.discriminator?.propertyName || commonTag(others);
      if (tag) return tagged(tagChoices(schema, others, tag, ctx), tag, value, path, ctx, disabled);
      return jsonBox(value, disabled);
    }
    if (schema.enum) return choice(schema.enum, value, disabled);
    if ("const" in schema) return constant(schema.const);
    switch (schema.type) {
      case "boolean": return checkbox(value, disabled);
      case "integer": case "number": return number(schema, value, disabled);
      case "string": return text(schema, value, disabled, ctx.secrets.some((s) => startsWith(path, s)));
      case "array": return list(schema, value, path, ctx, disabled);
      case "object":
        if (schema.properties) return object(schema, value, path, ctx);
        if (schema.additionalProperties && typeof schema.additionalProperties === "object") {
          return table(schema.additionalProperties, value, path, ctx, disabled);
        }
        return jsonBox(value, disabled);
      default: return jsonBox(value, disabled);
    }
  }

  function object(schema, value, path, ctx) {
    value = value && typeof value === "object" ? value : {};
    const children = Object.entries(schema.properties).map(([name, prop]) => [
      name, field(name, prop, value[name], [...path, name], ctx),
    ]);
    const el = h("div", { class: path.length ? "nested" : "" }, ...children.map(([, c]) => c.el));
    return {
      el,
      get: () => Object.fromEntries(children.map(([name, c]) => [name, c.get()])),
    };
  }

  // dict[str, X]: entries with an editable key, plus "add".
  function table(valueSchema, value, path, ctx, disabled) {
    const entries = [];
    const box = h("div", { class: "nested" });
    const add = (key, entryValue) => {
      const keyInput = h("input", { type: "text", value: key, disabled, class: "mono" });
      const inner = control(valueSchema, entryValue, [...path, key], ctx);
      const entry = { keyInput, inner };
      const remove = h("button", { class: "small", disabled, onclick: () => {
        entries.splice(entries.indexOf(entry), 1);
        entry.el.remove();
      } }, "Remove");
      entry.el = h("details", { class: "item", open: Object.keys(value || {}).length <= 3 },
        h("summary", {}, h("span", { class: "grow" }, keyInput), remove),
        h("div", { class: "body" }, inner.el));
      ctx.fields.set(pathKey([...path, key]), entry.el);
      entries.push(entry);
      box.insertBefore(entry.el, adder);
    };
    const newKey = h("input", { type: "text", placeholder: "new key", disabled, class: "mono" });
    const adder = h("div", { class: "adder" }, newKey,
      h("button", { class: "small", disabled, onclick: () => {
        const key = newKey.value.trim();
        if (!key || entries.some((e) => e.keyInput.value === key)) return newKey.focus();
        add(key, blank(valueSchema, ctx));
        newKey.value = "";
      } }, "Add"));
    box.append(adder);
    for (const [key, entryValue] of Object.entries(value || {})) add(key, entryValue);
    return {
      el: box,
      get: () => Object.fromEntries(entries.map((e) => [e.keyInput.value.trim(), e.inner.get()])),
    };
  }

  // Lists. Lists of objects show each item collapsed under its name (updated while typing),
  // with a toolbar once they get long: a filter (matches any value in the item), expand or
  // collapse all, and per item move, duplicate and remove.
  function list(schema, value, path, ctx, disabled) {
    const itemSchema = deref(schema.items || {}, ctx);
    const complex = itemSchema.type === "object" || variantsOf(itemSchema, ctx).length > 1;
    const items = [];
    const box = h("div", { class: complex ? "nested" : "" });
    const count = h("span", { class: "muted" });
    const filter = h("input", { type: "search", class: "filter", placeholder: "Filter…" });
    let query = "";
    const matches = (item) => !query || JSON.stringify(item.inner.get()).toLowerCase().includes(query);
    const render = () => {
      items.forEach((item, i) => {
        // Paths follow positions, so errors land on the right item after reordering.
        ctx.fields.set(pathKey([...path, i]), item.el);
        box.insertBefore(item.el, adder);
        item.relabel?.(i);
        item.el.hidden = !matches(item);
      });
      const visible = items.filter((item) => !item.el.hidden).length;
      count.textContent = query ? `${visible} of ${items.length} shown` : `${items.length} items`;
      toolbar.hidden = !complex || items.length < 6;
    };
    const make = (itemValue, index) => {
      const inner = control(itemSchema, itemValue, [...path, index], ctx);
      const item = { inner };
      const move = (step) => () => {
        const i = items.indexOf(item);
        const j = i + step;
        if (j < 0 || j >= items.length) return;
        [items[i], items[j]] = [items[j], items[i]];
        render();
      };
      const remove = h("button", { class: "small", disabled, onclick: () => {
        items.splice(items.indexOf(item), 1);
        item.el.remove();
        render();
      } }, "Remove");
      const moves = [
        h("button", { class: "small", disabled, title: "Move up", onclick: move(-1) }, "↑"),
        h("button", { class: "small", disabled, title: "Move down", onclick: move(1) }, "↓"),
      ];
      if (complex) {
        const label = h("span", { class: "grow mono" });
        item.relabel = (i) => { label.textContent = itemLabel(item.inner.get(), i); };
        const copy = h("button", { class: "small", disabled, title: "Add a copy below", onclick: (e) => {
          e.preventDefault();
          const i = items.indexOf(item);
          const twin = make(structuredClone(item.inner.get()), i + 1);
          items.splice(i + 1, 0, twin);
          render();
          twin.el.open = true;
        } }, "Duplicate");
        const body = h("div", { class: "body" }, inner.el);
        const relabel = () => item.relabel(items.indexOf(item));
        body.addEventListener("input", relabel);
        body.addEventListener("change", relabel);
        item.el = h("details", { class: "item", open: (value || []).length <= 3 },
          h("summary", {}, label, ...moves, copy, remove), body);
      } else {
        item.el = h("div", { class: "row" }, h("div", { class: "grow" }, inner.el), ...moves, remove);
      }
      return item;
    };
    const openAll = (open) => () => items.forEach((item) => { if (!item.el.hidden) item.el.open = open; });
    const toolbar = h("div", { class: "list-toolbar" },
      filter, count,
      h("button", { class: "small", onclick: openAll(true) }, "Expand all"),
      h("button", { class: "small", onclick: openAll(false) }, "Collapse all"));
    filter.addEventListener("input", () => { query = filter.value.trim().toLowerCase(); render(); });
    const adder = h("div", { class: "adder" },
      h("button", { class: "small", disabled, onclick: () => {
        query = "";
        filter.value = "";
        items.push(make(blank(itemSchema, ctx), items.length));
        render();
        items.at(-1).el.setAttribute?.("open", "");
      } }, "Add"));
    if (complex) box.append(toolbar);
    box.append(adder);
    for (const itemValue of value || []) items.push(make(itemValue, items.length));
    render();
    return { el: box, get: () => items.map((item) => item.inner.get()) };
  }

  function itemLabel(value, index) {
    if (value && typeof value === "object") {
      for (const key of ["name", "title", "id", "command", "kind"]) {
        if (typeof value[key] === "string" && value[key]) return value[key];
      }
    }
    return `#${index + 1}`;
  }

  // X | None: a checkbox switches between "not set" (null) and a value.
  function optional(schema, value, path, ctx, disabled) {
    const inner = control(schema, value ?? blank(schema, ctx), path, ctx);
    const set = h("input", { type: "checkbox", checked: value !== null, disabled });
    const update = () => { inner.el.hidden = !set.checked; };
    set.addEventListener("change", update);
    update();
    return {
      el: h("div", {}, h("label", { class: "muted" }, set, " set"), inner.el),
      get: () => (set.checked ? inner.get() : null),
    };
  }

  // Every allowed value of the tag field, with the variant it selects. Pydantic's
  // discriminator mapping is the authority; without one, each variant contributes its
  // const, its enum values (one variant may cover several, e.g. Literal["a", "b"]) or
  // its default.
  function tagChoices(schema, variants, tag, ctx) {
    const mapping = schema.discriminator?.mapping;
    if (mapping) {
      // In declaration order: Pydantic sorts the mapping alphabetically.
      const refs = (schema.anyOf || schema.oneOf || []).map((s) => s.$ref);
      const choices = Object.entries(mapping).map(([value, ref]) => {
        const variant = deref({ $ref: ref }, ctx);
        const values = deref(variant.properties?.[tag] || {}, ctx).enum || [];
        return { value, variant, rank: [refs.indexOf(ref), values.indexOf(value)] };
      });
      choices.sort((a, b) => a.rank[0] - b.rank[0] || a.rank[1] - b.rank[1]);
      return choices.map(({ value, variant }) => ({ value, variant }));
    }
    return variants.flatMap((variant) => {
      const prop = deref(variant.properties?.[tag] || {}, ctx);
      const values = "const" in prop ? [prop.const] : prop.enum || ("default" in prop ? [prop.default] : []);
      return values.map((value) => ({ value, variant }));
    });
  }

  // A union of objects told apart by one field (Pydantic's discriminator): a labelled
  // select for that field, then the chosen variant's other fields.
  function tagged(choices, tag, value, path, ctx, disabled) {
    const choiceFor = (t) => choices.find((c) => c.value === t) || choices[0];
    const select = h("select", { disabled, onchange: () => show(carried()) },
      ...choices.map((c) => h("option", { value: c.value }, String(c.value))));
    select.value = choiceFor(value && value[tag]).value;
    const box = h("div", {});
    let inner;
    // Switching the tag keeps the values both variants share (id, name, ...).
    const carried = () => { try { return inner.get(); } catch { return {}; } };
    const show = (current) => {
      const variant = choiceFor(select.value).variant;
      const { [tag]: tagSchema = {}, ...others } = variant.properties || {};
      inner = control({ ...variant, properties: others }, current, path, ctx);
      const help = deref(tagSchema, ctx).description;
      const row = h("div", { class: "field" },
        h("div", { class: "label" }, h("code", {}, tag), help ? h("div", { class: "help" }, help) : null),
        h("div", { class: "control" }, select));
      ctx.fields.set(pathKey([...path, tag]), row);
      inner.el.prepend(row);
      box.replaceChildren(inner.el);
    };
    show(value);
    return { el: box, get: () => ({ [tag]: select.value, ...inner.get() }) };
  }

  function commonTag(variants) {
    if (!variants.every((v) => v.properties)) return null;
    const names = Object.keys(variants[0].properties);
    return names.find((name) =>
      variants.every((v) => v.properties[name] && ("const" in v.properties[name]))) || null;
  }

  function choice(options, value, disabled) {
    const select = h("select", { disabled },
      ...options.map((o) => h("option", { value: JSON.stringify(o) }, String(o))));
    select.value = JSON.stringify(value);
    return { el: select, get: () => JSON.parse(select.value) };
  }

  function constant(value) {
    return { el: h("code", { class: "muted" }, String(value)), get: () => value };
  }

  function checkbox(value, disabled) {
    const input = h("input", { type: "checkbox", checked: Boolean(value), disabled });
    return { el: h("label", {}, input), get: () => input.checked };
  }

  function number(schema, value, disabled) {
    const input = h("input", {
      type: "number", value: value ?? "", disabled,
      step: schema.type === "integer" ? "1" : "any",
      min: schema.minimum ?? schema.exclusiveMinimum, max: schema.maximum ?? schema.exclusiveMaximum,
    });
    return {
      el: input,
      // Unparseable input goes to the server as typed, so validation names the field.
      get: () => (input.value === "" ? null : Number.isNaN(Number(input.value)) ? input.value : Number(input.value)),
    };
  }

  function text(schema, value, disabled, secret) {
    const long = typeof value === "string" && (value.includes("\n") || value.length > 70);
    const input = long
      ? h("textarea", { disabled, rows: 3 }, value)
      : h("input", { type: secret ? "password" : "text", value: value ?? "", disabled, maxLength: schema.maxLength });
    if (long) input.value = value;
    return { el: input, get: () => input.value };
  }

  function jsonBox(value, disabled) {
    const area = h("textarea", { disabled, rows: 4 });
    area.value = JSON.stringify(value, null, 2);
    return {
      el: area,
      get: () => {
        try { return JSON.parse(area.value); }
        catch { throw new Error(`Not valid JSON: ${area.value.slice(0, 40)}…`); }
      },
    };
  }

  return { build, h };
})();
