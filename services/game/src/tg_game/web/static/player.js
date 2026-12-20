// Shared helpers for the player page and the pages features contribute.
//
// Feature pages import them by URL, no build step:
//
//   import { html, render, useState, api, Page } from "/static/player.js";
//
// - html, render and the hooks are Preact + htm (vendor/htm-preact.js): components are
//   functions returning html`<div>...</div>` templates.
// - api(method, path, body) calls a JSON endpoint and sends the X-Tgame header the server
//   requires on changes. It throws ApiError (with .status and .detail) on HTTP errors.
// - <Page feature="key" title=...> is the common frame: header with the viewer's name, logout,
//   links to the other pages, and a login prompt instead of the content while nobody is logged
//   in. With `feature`, the title configured for that feature's page wins over `title`.
//   Admins also get a link to the admin area (/admin).

import {
  html, render, useState, useEffect, useMemo, useCallback, useRef,
} from "/static/vendor/htm-preact.js";

export { html, render, useState, useEffect, useMemo, useCallback, useRef };

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
  }
}

export async function api(method, path, body) {
  const init = { method, headers: { "X-Tgame": "1" } };
  if (body !== undefined) {
    init.headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(body);
  }
  const response = await fetch(path, init);
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? null);
  return data;
}

// The session: { viewer, login, twitch_ready, dev_login, pages, admin }, or null while loading.
export function useSession() {
  const [session, setSession] = useState(null);
  const reload = useCallback(() => api("GET", "/api/session").then(setSession), []);
  useEffect(() => { reload(); }, [reload]);
  return [session, reload];
}

export function Page({ feature, title, children, admin = false }) {
  const [session, reload] = useSession();
  const logout = async () => { await api("POST", "/api/logout"); reload(); };
  if (session === null) return html`<div class="page"><p class="muted">Loading…</p></div>`;
  const viewer = session.viewer;
  const own = session.pages.find((p) => p.feature === feature);
  const heading = own ? own.title : title;
  document.title = heading;
  return html`
    <div class="page">
      <header class="top">
        <a class="brand" href="/">Player page</a>
        <span class="title">${heading}</span>
        ${viewer && (session.pages.length > 1 || session.admin) && html`
          <nav class="links">
            ${session.pages.filter((p) => p !== own).map((p) => html`<a href=${p.url}>${p.title}</a>`)}
            ${session.admin && !admin && html`<a href="/admin">Admin</a>`}
          </nav>`}
        ${viewer && html`
          <span class="who">${viewer.display_name}</span>
          <button class="ghost" onClick=${logout}>Log out</button>`}
      </header>
      ${!viewer ? html`<${Login} session=${session} onLogin=${reload} />`
        : admin && !session.admin ? html`<section class="card"><p class="error">Only admins can use this page.</p></section>`
        : children}
    </div>`;
}

// --- Login -------------------------------------------------------------------

export function Login({ session, onLogin }) {
  return html`
    <section class="card login">
      <h2>Log in with Twitch</h2>
      <p class="muted">So the game knows which cards are yours.</p>
      ${!session.twitch_ready && html`
        <p class="error">Twitch logins aren't set up yet (the streamer needs to configure the
          Twitch app's client ID).</p>`}
      ${session.twitch_ready && session.login === "device_code" && html`<${DeviceLogin} onLogin=${onLogin} />`}
      ${session.twitch_ready && session.login === "redirect" && html`
        <a class="button" href="/login/twitch">Log in with Twitch</a>`}
      ${session.dev_login && html`<${DevLogin} onLogin=${onLogin} />`}
    </section>`;
}

function DeviceLogin({ onLogin }) {
  const [device, setDevice] = useState(null);
  const [error, setError] = useState("");
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const poll = (started) => {
    timer.current = setTimeout(async () => {
      try {
        const result = await api("POST", `/api/login/device/${started.id}`);
        if (result.status === "done") return onLogin();
        if (result.status === "failed") { setDevice(null); setError(result.message); return; }
        poll(started);
      } catch (e) {
        setDevice(null);
        setError(e.message);
      }
    }, Math.max(1, started.interval) * 1000);
  };
  const start = async () => {
    setError("");
    try {
      const started = await api("POST", "/api/login/device");
      setDevice(started);
      poll(started);
    } catch (e) {
      setError(e.message);
    }
  };

  if (!device) {
    return html`
      <button onClick=${start}>Log in with Twitch</button>
      ${error && html`<p class="error">${error}</p>`}`;
  }
  return html`
    <div class="device">
      <p>Open <a href=${device.verification_uri} target="_blank" rel="noopener">twitch.tv/activate</a>
        (on any device) and confirm this code:</p>
      <p class="code">${device.user_code}</p>
      <p class="muted">Waiting for Twitch… This page continues by itself.</p>
    </div>`;
}

function DevLogin({ onLogin }) {
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    try {
      await api("POST", "/api/login/dev", { name });
      onLogin();
    } catch (e) {
      setError(e.status === 422 ? "Letters, digits and _ only (up to 25)." : e.message);
    }
  };
  return html`
    <form class="dev" onSubmit=${submit}>
      <p class="muted">Dev login (testing only): any name, no Twitch.</p>
      <input value=${name} onInput=${(e) => setName(e.target.value)} placeholder="Viewer name" />
      <button class="ghost" type="submit" disabled=${!name}>Log in</button>
      ${error && html`<p class="error">${error}</p>`}
    </form>`;
}

// --- Small building blocks ---------------------------------------------------

// A button that runs an async action, disables itself meanwhile and asks first if `confirm`.
export function ActionButton({ action, confirm, children, class: cls = "", disabled = false, onError }) {
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (confirm && !window.confirm(confirm)) return;
    setBusy(true);
    try {
      await action();
    } catch (e) {
      (onError || ((err) => window.alert(err.message)))(e);
    } finally {
      setBusy(false);
    }
  };
  return html`<button class=${cls} disabled=${disabled || busy} onClick=${run}>${children}</button>`;
}

// Loads a stylesheet once, e.g. from a feature's admin module: loadStyles("/f/key/x.css").
export function loadStyles(href) {
  if (document.querySelector(`link[rel="stylesheet"][href="${href}"]`)) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = href;
  document.head.append(link);
}
