// What the app shell offers its pages: useShell() → { act, flash, navigate, guardLeaving }.

import { createContext, useContext, useEffect } from "/static/common/kit.js";

export const ShellContext = createContext(null);

/**
 * @returns {{
 *   act: (method: string, url: string) => Promise<void>,
 *   flash: (text: string) => void,
 *   navigate: (path: string) => void,
 *   guardLeaving: (mayLeave: (() => boolean) | null) => void,
 * }}
 * - act(method, url): call a system endpoint that answers with a state snapshot, show the
 *   snapshot at once, show a failure as a banner.
 * - flash(text): an error banner that goes away by itself.
 * - navigate(path): go to another page of the registry (links do this by themselves).
 * - guardLeaving(fn): before leaving the page, fn() must return true (e.g. after asking).
 */
export function useShell() {
  return useContext(ShellContext);
}

// Ask before leaving the page (another page, reload, closing the tab) while dirty() is true.
export function useLeaveGuard(dirty, question) {
  const { guardLeaving } = useShell();
  useEffect(() => {
    guardLeaving(() => !dirty() || window.confirm(question()));
    const beforeUnload = (event) => {
      if (dirty()) event.preventDefault(); // the browser asks "Leave site?"
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => {
      guardLeaving(null);
      window.removeEventListener("beforeunload", beforeUnload);
    };
  }, []);
}
