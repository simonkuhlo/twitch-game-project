const isTable = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

// A JSON merge patch (RFC 7396), like merge_patch in tg_runtime/live_cues.py.
export function mergePatch(state, changes) {
  const merged = { ...state };
  for (const [key, value] of Object.entries(changes)) {
    if (value === null) delete merged[key];
    else if (isTable(value)) merged[key] = mergePatch(isTable(merged[key]) ? merged[key] : {}, value);
    else merged[key] = value;
  }
  return merged;
}
