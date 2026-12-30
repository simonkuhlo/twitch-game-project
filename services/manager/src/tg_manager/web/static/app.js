// The app shell of the manager UI: header (system status, Start/Stop/Restart, connection),
// banners (operator prompts, config error, "restart to apply", failures), navigation, and
// the page the URL names (see pages.js). Pages switch without reloading.

import {
  html, render, useState, useEffect, useRef, useMemo, useCallback, api, ActionButton, StatusPill, Banner,
} from "/static/common/kit.js";
import { pages } from "./pages.js";
import { StoreContext, useManagerSocket, useStore } from "./store.js";
import { ShellContext, useShell } from "./shell.js";

/** @typedef {import("./types.js").StateSnapshot} StateSnapshot */

const FLASH_MS = 8000;

/** @param {StateSnapshot} s */
function systemStatus(s) {
  if (!s.system.built) return s.system.config_error ? ["config error", "error"] : ["not built", ""];
  const states = s.services.map((x) => x.state);
  if (states.length && states.every((x) => x === "running")) return ["running", "running"];
  if (states.some((x) => x === "stopping")) return ["stopping", "stopping"];
  if (states.some((x) => x === "failed")) return ["failed", "failed"];
  if (states.some((x) => x === "running")) return ["partly running", "partial"];
  return ["stopped", ""];
}

function useRouter() {
  const [path, setPath] = useState(location.pathname);
  const mayLeave = useRef(null);
  const shown = useRef(location.pathname);

  const navigate = useCallback((to) => {
    if (to === shown.current) return;
    if (mayLeave.current && !mayLeave.current()) return;
    history.pushState(null, "", to);
    shown.current = to;
    setPath(to);
  }, []);

  useEffect(() => {
    const back = () => {
      if (mayLeave.current && !mayLeave.current()) {
        history.pushState(null, "", shown.current); // stay: undo the browser's step
        return;
      }
      shown.current = location.pathname;
      setPath(location.pathname);
    };
    // Links to our own pages switch the page instead of loading it again.
    const click = (event) => {
      const link = event.target.closest?.("a[href]");
      if (!link || link.target || event.defaultPrevented || event.button !== 0
        || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const url = new URL(link.href);
      if (url.origin !== location.origin || !pages.some((p) => p.path === url.pathname)) return;
      event.preventDefault();
      navigate(url.pathname);
    };
    window.addEventListener("popstate", back);
    document.addEventListener("click", click);
    return () => {
      window.removeEventListener("popstate", back);
      document.removeEventListener("click", click);
    };
  }, [navigate]);

  return { path, navigate, guardLeaving: (fn) => { mayLeave.current = fn; } };
}

function App() {
  const store = useManagerSocket();
  const router = useRouter();
  const [flashed, setFlashed] = useState(null);

  const flash = useCallback((text) => {
    setFlashed(text);
    setTimeout(() => setFlashed((current) => (current === text ? null : current)), FLASH_MS);
  }, []);
  const act = useCallback(async (method, url, body) => {
    try {
      store.showState(await api(method, url, body));
    } catch (error) {
      flash(`${url}: ${error.message}`);
    }
  }, [flash]);
  const shell = useMemo(
    () => ({ act, flash, navigate: router.navigate, guardLeaving: router.guardLeaving }),
    [act, flash, router.navigate],
  );

  // The first state decides: until the setup is finished or dismissed, the start page is the
  // setup. Later the user goes where they want, also to the dashboard with an unfinished setup.
  const arrived = useRef(false);
  useEffect(() => {
    if (!store.state || arrived.current) return;
    arrived.current = true;
    if (!store.state.setup_finished && router.path === "/") router.navigate("/setup");
  }, [store.state]);

  const page = pages.find((p) => p.path === router.path);
  useEffect(() => {
    document.title = `${page ? page.title : "Not found"} · tgame manager`;
  }, [page]);

  return html`
    <${StoreContext.Provider} value=${store}>
      <${ShellContext.Provider} value=${shell}>
        <${Header} path=${router.path} />
        <${Banners} flashed=${flashed} />
        ${page ? html`<${page.component} key=${page.path} />` : html`
          <main class="single"><section class="panel padded">
            <p>There is no page at <code>${router.path}</code>. <a href="/">Go to the dashboard</a>.</p>
          </section></main>`}
      <//>
    <//>`;
}

function Header({ path }) {
  const { state, connected } = useStore();
  const { act } = useShell();
  const [label, tone] = state ? systemStatus(state) : ["…", ""];
  const services = state ? state.services : [];
  const current = pages.find((p) => p.path === path)?.parent ?? path;
  return html`
    <header>
      <h1>tgame manager</h1>
      <nav>
        ${pages.filter((p) => !p.parent).map((p) => html`<a href=${p.path} class=${p.path === current ? "active" : ""}>${p.title}</a>`)}
      </nav>
      <span id="system-status"><${StatusPill} tone=${tone}>${label}<//></span>
      <div class="buttons">
        <${ActionButton} disabled=${services.length > 0 && services.every((x) => x.state === "running")}
          action=${() => act("POST", "/api/system/start")}>Start<//>
        <${ActionButton} disabled=${!services.some((x) => x.state === "running")}
          action=${() => act("POST", "/api/system/stop")}>Stop<//>
        <${ActionButton} action=${() => act("POST", "/api/system/restart")}>Restart<//>
      </div>
      <span class=${connected ? "link-dot up" : "link-dot"}
        title=${connected ? "Connected to the manager" : "Not connected to the manager"}>●</span>
    </header>`;
}

function Banners({ flashed }) {
  const { state } = useStore();
  const { act } = useShell();
  if (!state && !flashed) return null;
  return html`
    <div id="banners">
      ${state?.prompts.map((prompt) => html`
        <${Banner} tone="prompt">
          <span class="grow">${prompt.text}</span>
          ${prompt.url && html`<a href=${prompt.url} target="_blank" rel="noopener">Open</a>`}
        <//>`)}
      ${state?.system.config_error && html`
        <${Banner} tone="error">
          <div class="grow">
            <strong>The configuration is invalid. </strong>
            Fix it in <a href="/settings">Settings</a> (or the files), then press Start.
            <pre>${state.system.config_error}</pre>
          </div>
        <//>`}
      ${state?.system.config_changed && html`
        <${Banner} tone="notice">
          <span class="grow">Settings were saved. Restart the system to apply them.</span>
          <${ActionButton} class="primary" action=${() => act("POST", "/api/system/restart")}>Restart now<//>
        <//>`}
      ${flashed && html`<${Banner} tone="error">${flashed}<//>`}
    </div>`;
}

render(html`<${App} />`, document.getElementById("app"));
