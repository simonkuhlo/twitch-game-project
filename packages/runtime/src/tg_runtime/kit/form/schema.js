// Reading JSON schemas as Pydantic's model_json_schema() writes them. No UI in here.

export const pathKey = (path) => JSON.stringify(path);

export const startsWith = (path, prefix) =>
  prefix.length <= path.length && prefix.every((part, i) => part === path[i]);

// Follow "$ref": "#/$defs/Name", keeping sibling keys such as "default" or "description".
export function deref(schema, defs) {
  if (!schema || !schema.$ref) return schema || {};
  const { $ref, ...rest } = schema;
  const target = defs[$ref.split("/").pop()] || {};
  return deref({ ...target, ...rest }, defs);
}

export function variantsOf(schema, defs) {
  return (schema.anyOf || schema.oneOf || []).map((s) => deref(s, defs));
}

// The non-null variants of a union (X | None has one).
export function nonNullVariants(schema, defs) {
  return variantsOf(schema, defs).filter((v) => v.type !== "null");
}

// A sensible starting value for a newly added list item or table entry.
export function blank(schema, defs) {
  schema = deref(schema, defs);
  if ("default" in schema) return structuredClone(schema.default);
  if ("const" in schema) return schema.const;
  if (schema.enum) return schema.enum[0];
  const variants = variantsOf(schema, defs);
  if (variants.length) {
    if (variants.some((v) => v.type === "null")) return null;
    return blank(variants[0], defs);
  }
  switch (schema.type) {
    case "object": {
      const value = {};
      for (const [name, prop] of Object.entries(schema.properties || {})) {
        if ((schema.required || []).includes(name)) value[name] = blank(prop, defs);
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

// The field telling a union's object variants apart: Pydantic's discriminator, or a field
// that is a constant in every variant.
export function tagOf(schema, variants) {
  if (schema.discriminator?.propertyName) return schema.discriminator.propertyName;
  if (!variants.length || !variants.every((v) => v.properties)) return null;
  const names = Object.keys(variants[0].properties);
  return names.find((name) =>
    variants.every((v) => v.properties[name] && ("const" in v.properties[name]))) || null;
}

// Every allowed value of the tag field, with the variant it selects. Pydantic's
// discriminator mapping is the authority; without one, each variant contributes its
// const, its enum values (one variant may cover several, e.g. Literal["a", "b"]) or
// its default.
export function tagChoices(schema, variants, tag, defs) {
  const mapping = schema.discriminator?.mapping;
  if (mapping) {
    // In declaration order: Pydantic sorts the mapping alphabetically.
    const refs = (schema.anyOf || schema.oneOf || []).map((s) => s.$ref);
    const choices = Object.entries(mapping).map(([value, ref]) => {
      const variant = deref({ $ref: ref }, defs);
      const values = deref(variant.properties?.[tag] || {}, defs).enum || [];
      return { value, variant, rank: [refs.indexOf(ref), values.indexOf(value)] };
    });
    choices.sort((a, b) => a.rank[0] - b.rank[0] || a.rank[1] - b.rank[1]);
    return choices.map(({ value, variant }) => ({ value, variant }));
  }
  return variants.flatMap((variant) => {
    const prop = deref(variant.properties?.[tag] || {}, defs);
    const values = "const" in prop ? [prop.const] : prop.enum || ("default" in prop ? [prop.default] : []);
    return values.map((value) => ({ value, variant }));
  });
}

// A list item's title: its name (or title, id, ...) if it has one, else its position.
export function itemLabel(value, index) {
  if (value && typeof value === "object") {
    for (const key of ["name", "title", "id", "command", "kind"]) {
      if (typeof value[key] === "string" && value[key]) return value[key];
    }
  }
  return `#${index + 1}`;
}

// A value that can't be read from its control (e.g. invalid JSON in a text box). It sits in
// the form's value, so the form counts as changed; firstUnreadable() finds it before saving.
export class Unreadable {
  constructor(text, message) {
    this.text = text;
    this.message = message;
  }

  toJSON() {
    return { unreadable: this.text };
  }
}

export function firstUnreadable(value) {
  if (value instanceof Unreadable) return value;
  if (value && typeof value === "object") {
    for (const child of Object.values(value)) {
      const found = firstUnreadable(child);
      if (found) return found;
    }
  }
  return null;
}
