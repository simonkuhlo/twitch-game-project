// The admin area. Every page has an address of its own:
//
//   /admin/players                         the players (?q=...&sort=...)
//   /admin/players/<id>/<feature>/<tab>    one player, one of the features' tabs
//   /admin/f/<feature>/<page>              a feature's page or tool; what follows is up to it
//   /admin/setup/<feature>                 a feature's guided setup
//
// The page itself knows no feature. The server tells which pages, tools and tabs there are
// (/api/admin/menu) and lists the players with the features' columns (/api/admin/players).
// Tabs and pages are ES modules the features ship, exporting PlayerTab({ player, base }) or
// AdminPage({ base }), a guided setup SetupPage({ base }); they talk to their feature's admin API at /f/<feature>/api/admin/.

import {
  html, render, useState, useEffect, useRef, api, navigate, pathBelow, useLocation, useQueryState, useRouter,
  DataTable, SearchBox, Page, RESTARTED,
} from "/static/player.js";

const PLAYERS = "/admin/players";
const PER_PAGE = 50;

const pageUrl = (entry) => `/admin/f/${entry.feature}/${entry.key}`;
const setupUrl = (entry) => `/admin/setup/${entry.feature}`;
const playerUrl = (id) => `${PLAYERS}/${encodeURIComponent(id)}`;

function AdminArea() {
  useRouter("/admin");
  const { path, params } = useLocation();
  const [menu, setMenu] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const load = () => api("GET", "/api/admin/menu").then(setMenu).catch((e) => setError(e.message));
    load();
    window.addEventListener(RESTARTED, load); // features may offer more now
    return () => window.removeEventListener(RESTARTED, load);
  }, []);

  const parts = pathBelow(path, "/admin");
  useEffect(() => { // the start page, and addresses from before every page had its own
    if (parts.length > 0) return;
    const [player, tool, q] = ["player", "tool", "q"].map((name) => params.get(name));
    navigate(player ? playerUrl(player) : tool ? `/admin/f/${tool}` : PLAYERS + (q ? `?q=${encodeURIComponent(q)}` : ""),
      { replace: true });
  }, [path]);

  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!menu || parts.length === 0) return html`<p class="muted">Loading…</p>`;
  return html`
    <div class="admin">
      <${Menu} menu=${menu} path=${path} />
      <div class="admin-content"><${Content} parts=${parts} menu=${menu} /></div>
    </div>`;
}

function Menu({ menu, path }) {
  const link = (url, title) => {
    const current = path === url || path.startsWith(`${url}/`);
    return html`<a href=${url} aria-current=${current ? "page" : undefined}>${title}</a>`;
  };
  // Once a feature is ready, its setup is only opened from the manager.
  const setups = menu.setups.filter((setup) => !setup.ready || path === setupUrl(setup));
  return html`
    <nav class="admin-menu" aria-label="Admin area">
      ${setups.map((setup) => link(setupUrl(setup), setup.title))}
      ${link(PLAYERS, "Players")}
      ${menu.pages.map((page) => link(pageUrl(page), page.title))}
      ${menu.tools.length > 0 && html`
        <h2>Tools</h2>
        ${menu.tools.map((tool) => link(pageUrl(tool), tool.title))}`}
    </nav>`;
}

function Content({ parts, menu }) {
  const [section, ...rest] = parts;
  if (section === "players" && rest.length === 0) return html`<${Players} />`;
  if (section === "players") {
    const [id, ...tab] = rest;
    return html`<${Player} key=${id} id=${id} tab=${tab.slice(0, 2).join("/")} tabs=${menu.tabs} />`;
  }
  const setup = section === "setup" && menu.setups.find((s) => s.feature === rest[0]);
  if (setup) {
    return html`
      <${Titled} title=${setup.title} />
      <${Module} key=${setup.module} url=${setup.module} name="SetupPage" props=${{ base: setupUrl(setup) }} />`;
  }
  const page = section === "f" && [...menu.pages, ...menu.tools].find((p) => p.feature === rest[0] && p.key === rest[1]);
  if (page) {
    return html`
      <${Titled} title=${page.title} />
      <${Module} key=${page.module} url=${page.module} name="AdminPage" props=${{ base: pageUrl(page) }} />`;
  }
  return html`
    <section class="card"><p>There is no such page. <a href=${PLAYERS}>Go to the players</a>.</p></section>`;
}

// The name of the browser tab, and so of bookmarks.
function Titled({ title }) {
  useEffect(() => { document.title = `${title} · Admin`; }, [title]);
  return null;
}

// Loads a feature's module once and shows the component it exports as `name`.
const modules = new Map();

function Module({ url, name, props }) {
  const [module, setModule] = useState(modules.get(url) || null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (module) return;
    import(url)
      .then((m) => { modules.set(url, m); setModule(m); })
      .catch((e) => setError(`Can't load the page: ${e.message}`));
  }, [url]);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!module) return html`<p class="muted">Loading…</p>`;
  return html`<${module[name]} ...${props} />`;
}

function Players() {
  const [{ q, sort }, set] = useQueryState({ q: "", sort: "" });
  const [limit, setLimit] = useState(PER_PAGE);
  const [found, setFound] = useState(null);
  const [error, setError] = useState("");
  const latest = useRef(0); // answers may arrive in another order
  useEffect(() => {
    const request = ++latest.current;
    const query = new URLSearchParams({ q: q.slice(0, 50), sort, limit });
    api("GET", `/api/admin/players?${query}`)
      .then((list) => { if (request === latest.current) { setFound(list); setError(""); } })
      .catch((e) => { if (request === latest.current) setError(e.message); });
  }, [q, sort, limit]);

  const columns = [
    { key: "name", title: "Name", cell: (p) => html`<a href=${playerUrl(p.id)}>${p.display_name}</a>` },
    { key: "login", title: "Login", cell: (p) => html`<span class="muted">${p.login}</span>` },
    ...(found?.columns || []).map((column) => ({
      ...column,
      numeric: found.players.some((p) => typeof p.values[column.key] === "number"),
      cell: (p) => p.values[column.key] ?? "",
    })),
  ];
  return html`
    <${Titled} title="Players" />
    <section class="card">
      <div class="row">
        <h2 class="grow">Players</h2>
        <${SearchBox} value=${q} placeholder="Search by name or login" maxlength="50" autofocus
          onSearch=${(text) => { setLimit(PER_PAGE); set({ q: text }); }} />
      </div>
      ${error && html`<p class="error">${error}</p>`}
      ${!found ? !error && html`<p class="muted">Loading…</p>` : html`
        <${DataTable} columns=${columns} rows=${found.players} sort=${sort} onSort=${(next) => set({ sort: next })}
          empty=${q ? "Nobody found." : "Nobody has played yet."} />
        ${found.total > found.players.length && html`
          <div class="row">
            <span class="muted">${found.players.length} of ${found.total} players</span>
            ${limit < 1000
              ? html`<button class="ghost" onClick=${() => setLimit(Math.min(limit + PER_PAGE, 1000))}>Show more</button>`
              : html`<span class="muted">Search to find the others.</span>`}
          </div>`}`}
    </section>`;
}

function Player({ id, tab, tabs }) {
  const [player, setPlayer] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("GET", `/api/admin/players/${encodeURIComponent(id)}`).then(setPlayer)
      .catch((e) => setError(e.status === 404 ? "There is no such player." : e.message));
  }, []);
  const url = (entry) => `${playerUrl(id)}/${entry.feature}/${entry.key}`;
  const current = tabs.find((t) => `${t.feature}/${t.key}` === tab);
  useEffect(() => { if (!tab && tabs.length > 0) navigate(url(tabs[0]), { replace: true }); }, [tab]);

  const several = new Set(tabs.map((t) => t.feature)).size > 1;
  return html`
    <nav class="breadcrumbs" aria-label="Breadcrumbs">
      <a href=${PLAYERS}>Players</a> <span aria-hidden="true">›</span> <span>${player?.display_name || id}</span>
    </nav>
    ${error && html`<section class="card"><p class="error">${error}</p></section>`}
    ${player && html`
      <${Titled} title=${player.display_name} />
      <section class="card player-head">
        <h2>${player.display_name}</h2>
        <p class="muted">Login <code>${player.login}</code> · id <code>${player.id}</code></p>
        ${tabs.length === 0 && html`<p class="muted">No feature keeps anything to show here.</p>`}
        <nav class="tab-links" aria-label="About this player">
          ${tabs.map((t) => html`
            <a href=${url(t)} aria-current=${t === current ? "page" : undefined}>${several && `${t.feature_title}: `}${t.title}</a>`)}
        </nav>
      </section>
      ${current && html`<${Module} key=${current.module} url=${current.module} name="PlayerTab" props=${{ player, base: url(current) }} />`}
      ${tab && !current && html`<section class="card"><p class="muted">There is no such tab.</p></section>`}`}`;
}

render(html`<${Page} title="Admin" admin><${AdminArea} /><//>`, document.getElementById("app"));
