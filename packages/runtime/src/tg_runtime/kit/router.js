// Pages with addresses, without loading the page again for each.
//
// - useRouter(prefix): turns it on. Links (plain <a href>) to addresses at or below `prefix`
//   switch the page. Call it once, at the top of the app.
// - useLocation(): { path, params } of the address now; the component renders again when it
//   changes. pathBelow(path, base) gives the decoded parts of `path` after `base`.
// - navigate(url, { replace }): go somewhere from code.
// - useQueryState(defaults): values kept in the address (?q=...), so a reload or a bookmark
//   shows the same view.
// - useLeaveGuard(dirty, question): asks before unsaved changes are lost.

import { useCallback, useEffect, useState } from "./vendor/htm-preact.js";

const listeners = new Set(); // told about every new address
const guards = new Set(); // functions; the page may be left if all return true
let shown = location.pathname + location.search;

const here = () => location.pathname + location.search;
const pathOf = (url) => new URL(url, location.origin).pathname;
const mayLeave = () => [...guards].every((guard) => guard());

function changed() {
  shown = here();
  listeners.forEach((listener) => listener());
}

/** Whether it went there: no if there are unsaved changes and the user stays. `replace`
 * doesn't add a step for the Back button. A new query on the same page never asks. */
export function navigate(url, { replace = false } = {}) {
  if (url === here()) return true;
  if (pathOf(url) !== location.pathname && !mayLeave()) return false;
  history[replace ? "replaceState" : "pushState"](null, "", url);
  changed();
  return true;
}

export function useRouter(prefix) {
  useEffect(() => {
    const ours = (path) => path === prefix || path.startsWith(`${prefix}/`);
    const back = () => {
      if (pathOf(shown) !== location.pathname && !mayLeave()) {
        history.pushState(null, "", shown); // stay: undo the browser's step
        return;
      }
      changed();
    };
    const click = (event) => {
      const link = event.target.closest?.("a[href]");
      if (!link || link.target || link.hasAttribute("download") || event.defaultPrevented || event.button !== 0
        || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const url = new URL(link.href);
      if (url.origin !== location.origin || !ours(url.pathname)) return;
      event.preventDefault();
      if (navigate(url.pathname + url.search)) window.scrollTo(0, 0);
    };
    window.addEventListener("popstate", back);
    document.addEventListener("click", click);
    return () => {
      window.removeEventListener("popstate", back);
      document.removeEventListener("click", click);
    };
  }, [prefix]);
}

export function useLocation() {
  const [, render] = useState(0);
  const rendered = here();
  useEffect(() => {
    const listener = () => render((n) => n + 1);
    listeners.add(listener);
    if (here() !== rendered) listener(); // changed before this effect ran
    return () => listeners.delete(listener);
  }, []);
  return { path: location.pathname, params: new URLSearchParams(location.search) };
}

/** `pathBelow("/admin/players/7", "/admin")` is `["players", "7"]`. */
export function pathBelow(path, base) {
  return path.slice(base.length).split("/").filter(Boolean).map((part) => {
    try { return decodeURIComponent(part); } catch { return part; }
  });
}

/** `[values, set]`: texts from the address's query, by name. `set({ name: value })` changes
 * some of them; those that equal their default are left out of the address. */
export function useQueryState(defaults) {
  const { params } = useLocation();
  const values = Object.fromEntries(
    Object.entries(defaults).map(([name, value]) => [name, params.get(name) ?? value]));
  const set = useCallback((change) => {
    const next = new URLSearchParams(location.search);
    for (const [name, value] of Object.entries(change)) {
      if (value === defaults[name]) next.delete(name); else next.set(name, value);
    }
    const query = next.toString();
    navigate(location.pathname + (query && `?${query}`), { replace: true });
  }, []);
  return [values, set];
}

/** While `dirty()` is true, leaving the page asks `question()` first (the browser its own
 * question on a reload or when the tab is closed). */
export function useLeaveGuard(dirty, question = () => "Discard the unsaved changes?") {
  useEffect(() => {
    const guard = () => !dirty() || window.confirm(question());
    const beforeUnload = (event) => { if (dirty()) event.preventDefault(); };
    guards.add(guard);
    window.addEventListener("beforeunload", beforeUnload);
    return () => {
      guards.delete(guard);
      window.removeEventListener("beforeunload", beforeUnload);
    };
  }, []);
}
