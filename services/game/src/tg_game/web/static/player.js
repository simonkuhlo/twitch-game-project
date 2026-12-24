// Helpers for the player page and the pages features contribute.
//
// Feature pages import them by URL, no build step:
//
//   import { html, render, useState, api, Page } from "/static/player.js";
//
// - Everything of the shared frontend kit (/static/common/kit.js) is re-exported: html, render
//   and the hooks (Preact + htm), api(method, path, body) with ApiError (.status, .detail,
//   .errors), useSocket, ActionButton, StatusPill, Banner, loadStyles.
// - <Page feature="key" title=...> is the common frame: header with the viewer's name, logout,
//   links to the other pages, and a login prompt instead of the content while nobody is logged
//   in. With `feature`, the title configured for that feature's page wins over `title`.
//   Admins also get a link to the admin area (/admin). `wide` uses more of a large screen.

import { html, useState, useEffect, useCallback, useRef, api } from "/static/common/kit.js";

export * from "/static/common/kit.js";

// The session: { viewer, login, twitch_ready, dev_login, pages, admin }, or null while loading.
export function useSession() {
  const [session, setSession] = useState(null);
  const reload = useCallback(() => api("GET", "/api/session").then(setSession), []);
  useEffect(() => { reload(); }, [reload]);
  return [session, reload];
}

export function Page({ feature, title, children, admin = false, wide = admin }) {
  const [session, reload] = useSession();
  const logout = async () => { await api("POST", "/api/logout"); reload(); };
  const own = session?.pages.find((p) => p.feature === feature);
  const heading = own ? own.title : title;
  useEffect(() => { document.title = heading; }, [heading]);
  if (session === null) return html`<div class="page"><p class="muted">Loading…</p></div>`;
  const viewer = session.viewer;
  return html`
    <div class=${wide ? "page wide" : "page"}>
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

// Why a redirect login came back without a viewer: /login/callback adds ?login=<reason>.
const LOGIN_PROBLEMS = {
  declined: "The login was cancelled.",
  expired: "The login took too long or was started elsewhere. Try again.",
  unavailable: "Twitch isn't answering right now. Try again in a moment.",
  failed: "Twitch didn't accept the login. Try again.",
};

export function Login({ session, onLogin }) {
  const problem = LOGIN_PROBLEMS[new URLSearchParams(location.search).get("login")];
  return html`
    <section class="card login">
      <h2>Log in with Twitch</h2>
      <p class="muted">So the game knows who you are.</p>
      ${!session.twitch_ready && html`
        <p class="error">Twitch logins aren't set up yet (the streamer needs to configure the
          Twitch app's client ID).</p>`}
      ${session.twitch_ready && session.login === "device_code" && html`<${DeviceLogin} onLogin=${onLogin} />`}
      ${session.twitch_ready && session.login === "redirect" && html`
        <a class="button" href=${`/login/twitch?next=${encodeURIComponent(location.pathname)}`}>Log in with Twitch</a>
        ${problem && html`<p class="error">${problem}</p>`}`}
      ${session.dev_login && html`<${DevLogin} onLogin=${onLogin} />`}
    </section>`;
}

function DeviceLogin({ onLogin }) {
  const [device, setDevice] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);

  const poll = (started) => {
    timer.current = setTimeout(async () => {
      try {
        const result = await api("POST", `/api/login/device/${started.id}`);
        if (result.status === "done") return onLogin();
        if (result.status === "failed") { setDevice(null); setError(result.message); return; }
        setNotice(result.message);
        poll(started);
      } catch (e) {
        setDevice(null);
        setError(e.message);
      }
    }, Math.max(1, started.interval) * 1000);
  };
  const start = async () => {
    setError("");
    setNotice("");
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
      <p class="muted">${notice || "Waiting for Twitch… This page continues by itself."}</p>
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
