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
//   Admins also get a link to the admin area (/admin), everyone the choice of a theme. `wide` uses more of a large screen.
// - restartSystem() applies saved changes from the admin area and resolves when the game is back.

import { html, useState, useEffect, useCallback, useRef, api } from "/static/common/kit.js";

export * from "/static/common/kit.js";

// Restarts the whole system, so that saved changes apply, and waits until it is back. For admins.
export async function restartSystem() {
  const { run } = await api("GET", "/api/reach");
  await api("POST", "/api/admin/restart");
  for (const giveUp = Date.now() + RESTART_TIMEOUT_MS; Date.now() < giveUp;) {
    await new Promise((resolve) => setTimeout(resolve, 300));
    try {
      if ((await api("GET", "/api/reach")).run !== run) {
        window.dispatchEvent(new Event(RESTARTED));
        return;
      }
    } catch { /* not back yet */ }
  }
  throw new Error("The game didn't come back. The manager shows what is wrong.");
}

const RESTART_TIMEOUT_MS = 30_000;
/** Event on `window`: the system was restarted from this page. */
export const RESTARTED = "tgame:restarted";

// Applies the theme chosen on the server without a reload, which would lose unsaved input: the
// new stylesheet goes first, like the @import in player.css, and then replaces the old one.
async function showTheme() {
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = `/theme.css?${Date.now()}`; // another address, so the browser asks again
  link.dataset.theme = "";
  const old = [...document.querySelectorAll("link[data-theme]")];
  await new Promise((resolve, reject) => {
    link.onload = resolve;
    link.onerror = () => { link.remove(); reject(new Error("Can't load the theme.")); };
    document.head.prepend(link);
  });
  old.forEach((e) => e.remove());
  const page = [...document.styleSheets].find((s) => s.href?.endsWith("/static/player.css"));
  const imported = [...(page?.cssRules || [])].findIndex((r) => r.href === "/theme.css");
  if (imported >= 0) page.deleteRule(imported);
}

function ThemeChoice() {
  const [info, setInfo] = useState(null);
  useEffect(() => { api("GET", "/api/theme").then(setInfo).catch(() => {}); }, []); // the page works without
  if (!info || info.themes.length === 0) return null;
  const choose = async (event) => {
    const theme = event.target.value || null;
    try {
      await api("POST", "/api/theme", { theme });
      setInfo({ ...info, chosen: theme });
      await showTheme();
    } catch (e) {
      window.alert(e.message);
    }
  };
  return html`
    <select aria-label="Theme" title="Theme" value=${info.chosen || ""} onChange=${choose}>
      <option value="">Streamer's choice</option>
      ${info.themes.map((t) => html`<option value=${t.key}>${t.title}</option>`)}
    </select>`;
}

// The session: { viewer, login, twitch_ready, dev_login, dev_admins, pages, admin, operator }, or null while
// loading. `operator`: the admin area was opened from the manager; `viewer` can still be null.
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
  const known = viewer || session.operator;
  return html`
    <div class=${wide ? "page wide" : "page"}>
      <header class="top">
        <a class="brand" href="/">Player page</a>
        <span class="title">${heading}</span>
        ${known && (session.pages.length > 1 || session.admin) && html`
          <nav class="links">
            ${session.pages.filter((p) => p !== own).map((p) => html`<a href=${p.url}>${p.title}</a>`)}
            ${session.admin && !admin && html`<a href="/admin">Admin</a>`}
          </nav>`}
        <${ThemeChoice} />
        ${known && html`
          ${session.operator && html`<span class="who" title="Signed in from the manager">This computer</span>`}
          ${viewer && html`<span class="who">${viewer.display_name}</span>`}
          <button class="ghost" onClick=${logout}>Log out</button>`}
      </header>
      ${admin && session.admin ? children
        : !viewer ? html`<${Login} session=${session} onLogin=${reload} admin=${admin} />`
        : admin ? html`<section class="card"><p class="error">Only admins can use this page.</p></section>`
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
const USED_LINK = "This link was used already or is too old. Open the admin area from the manager again.";

export function Login({ session, onLogin, admin = false }) {
  const reason = new URLSearchParams(location.search).get("login");
  const problem = LOGIN_PROBLEMS[reason];
  return html`
    <section class="card login">
      <h2>Log in with Twitch</h2>
      <p class="muted">So the game knows who you are.</p>
      ${reason === "link" && html`<p class="error">${USED_LINK}</p>`}
      ${admin && html`<p class="muted">On the computer the game runs on, you don't need to: click <b>Open Admin
        area</b> in the manager.</p>`}
      ${!session.twitch_ready && html`
        <p class="error">Twitch logins aren't set up yet (the streamer needs to configure the
          Twitch app's client ID).</p>`}
      ${session.twitch_ready && session.login === "device_code" && html`<${DeviceLogin} onLogin=${onLogin} />`}
      ${session.twitch_ready && session.login === "redirect" && html`
        <a class="button" href=${`/login/twitch?next=${encodeURIComponent(location.pathname)}`}>Log in with Twitch</a>
        ${problem && html`<p class="error">${problem}</p>`}`}
      ${session.dev_login && html`<${DevLogin} admins=${session.dev_admins} onLogin=${onLogin} />`}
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

function DevLogin({ admins, onLogin }) {
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const logIn = async (as) => {
    try {
      await api("POST", "/api/login/dev", { name: as });
      onLogin();
    } catch (e) {
      setError(e.status === 422 ? "Letters, digits and _ only (up to 25)." : e.message);
    }
  };
  return html`
    <form class="dev" onSubmit=${(event) => { event.preventDefault(); logIn(name); }}>
      <p class="muted">Dev login (testing only): any name, no Twitch.</p>
      ${admins.map((admin) => html`
        <p><button type="button" onClick=${() => logIn(admin)}>Continue as ${admin}</button></p>`)}
      <input value=${name} onInput=${(e) => setName(e.target.value)} placeholder="Viewer name" />
      <button class="ghost" type="submit" disabled=${!name}>Log in</button>
      ${error && html`<p class="error">${error}</p>`}
    </form>`;
}
