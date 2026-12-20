// What the manager tells the page over its WebSocket, kept in one place for all pages:
// the latest state snapshot, and the newest bus messages and log lines.

import { createContext, useContext, useReducer, useSocket } from "/static/common/kit.js";

/** @typedef {import("./types.js").StateSnapshot} StateSnapshot */
/** @typedef {import("./types.js").UiMessage} UiMessage */

const MAX_ENTRIES = 1000;
let seq = 0;

const withId = (entry) => ({ ...entry, id: ++seq });
const newest = (entries) => entries.slice(0, MAX_ENTRIES);

/**
 * @param {{ state: StateSnapshot | null, events: object[], log: object[] }} store
 * @param {UiMessage | { type: "clear", list: "events" | "log" }} update
 */
function reduce(store, update) {
  switch (update.type) {
    case "history": {
      const entries = update.entries.map(withId).reverse(); // newest first
      return {
        ...store,
        events: newest(entries.filter((e) => e.type === "message")),
        log: newest(entries.filter((e) => e.type === "log")),
      };
    }
    case "state": return { ...store, state: update };
    case "message": return { ...store, events: newest([withId(update), ...store.events]) };
    case "log": return { ...store, log: newest([withId(update), ...store.log]) };
    case "clear": return { ...store, [update.list]: [] };
    default: return store;
  }
}

export const StoreContext = createContext(null);

// The store for the whole app; pages read it with useStore().
export function useManagerSocket() {
  const [store, dispatch] = useReducer(reduce, { state: null, events: [], log: [] });
  const connected = useSocket("/ws", dispatch);
  return {
    ...store,
    connected,
    /** A snapshot from an HTTP answer (e.g. after Start), before the WebSocket sends it. */
    showState: (snapshot) => dispatch(snapshot),
    clear: (list) => dispatch({ type: "clear", list }),
  };
}

/** @returns {ReturnType<typeof useManagerSocket>} */
export function useStore() {
  return useContext(StoreContext);
}
