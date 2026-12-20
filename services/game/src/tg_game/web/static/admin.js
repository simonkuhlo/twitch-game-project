// The admin area: find a player, then edit what each feature keeps of them.
//
// The page itself knows no feature. It asks the server for the features' admin panels
// (/api/admin/panels) and searches players across all features (/api/admin/players?q=).
// Each panel is an ES module a feature ships, exporting PlayerPanel({ player }); it talks to
// its feature's admin API at /f/<feature>/api/admin/.
//
// Features can also contribute tool pages that aren't about one player (/api/admin/tools):
// modules exporting AdminPage(), shown as tabs next to "Players" (?tool=<feature>/<key>).
//
// The selected player, the search and the tool are kept in the URL (?q=...&player=<id>), so a
// reload or a shared link opens the same view.

import { html, render, useState, useEffect, useRef, api, Page } from "/static/player.js";

function AdminArea() {
  const [tools, setTools] = useState([]);
  const [tool, setTool] = useState(new URLSearchParams(location.search).get("tool"));
  useEffect(() => { api("GET", "/api/admin/tools").then(setTools).catch(() => setTools([])); }, []);
  const open = (key) => {
    setTool(key);
    history.replaceState(null, "", key ? `?tool=${encodeURIComponent(key)}` : location.pathname);
  };
  const current = tools.find((t) => `${t.feature}/${t.key}` === tool);
  return html`
    ${tools.length > 0 && html`
      <nav class="admin-tabs">
        <button class=${current ? "ghost" : ""} onClick=${() => open(null)}>Players</button>
        ${tools.map((t) => html`
          <button class=${current === t ? "" : "ghost"} onClick=${() => open(`${t.feature}/${t.key}`)}>${t.title}</button>`)}
      </nav>`}
    ${current ? html`<${ToolPage} key=${current.module} tool=${current} />` : html`<${Admin} />`}`;
}

function ToolPage({ tool }) {
  const [module, setModule] = useState(modules.get(tool.module) || null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (module) return;
    import(tool.module)
      .then((m) => { modules.set(tool.module, m); setModule(m); })
      .catch((e) => setError(`Can't load the page: ${e.message}`));
  }, [tool.module]);
  if (error) return html`<section class="card"><p class="error">${error}</p></section>`;
  if (!module) return html`<p class="muted">Loading…</p>`;
  return html`<div class="admin-tool"><${module.AdminPage} /></div>`;
}

function Admin() {
  const params = new URLSearchParams(location.search);
  const [query, setQuery] = useState(params.get("q") || "");
  const [results, setResults] = useState(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [panels, setPanels] = useState(null);
  const wanted = useRef(params.get("player"));

  useEffect(() => {
    api("GET", "/api/admin/panels").then(setPanels).catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    const timer = setTimeout(async () => {
      try {
        const found = await api("GET", `/api/admin/players?q=${encodeURIComponent(query.trim())}`);
        setResults(found);
        setError("");
        if (wanted.current) {
          setSelected(found.find((p) => p.id === wanted.current) || null);
          wanted.current = null;
        }
      } catch (e) {
        setError(e.message);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [query]);

  useEffect(() => {
    const url = new URLSearchParams();
    if (query) url.set("q", query);
    if (selected) url.set("player", selected.id);
    const search = url.toString();
    history.replaceState(null, "", search ? `?${search}` : location.pathname);
  }, [query, selected]);

  return html`
    <div class="admin">
      <section class="card search">
        <h2>Players</h2>
        <input type="search" value=${query} placeholder="Search by name or login"
          onInput=${(e) => setQuery(e.target.value)} autofocus />
        ${error && html`<p class="error">${error}</p>`}
        ${results === null ? html`<p class="muted">Searching…</p>`
          : results.length === 0 ? html`<p class="muted">Nobody found.</p>`
          : html`
            <ul class="results">
              ${results.map((p) => html`
                <li key=${p.id}>
                  <button class=${selected?.id === p.id ? "picked" : "ghost"} onClick=${() => setSelected(p)}>
                    <strong>${p.display_name}</strong>
                    ${p.login !== p.display_name.toLowerCase() && html` <span class="muted">${p.login}</span>`}
                  </button>
                </li>`)}
            </ul>`}
      </section>
      <div class="player">
        ${selected ? html`<${Player} key=${selected.id} player=${selected} panels=${panels || []} />`
          : html`<section class="card"><p class="muted">Pick a player to see and edit their data.</p></section>`}
      </div>
    </div>`;
}

function Player({ player, panels }) {
  return html`
    <section class="card who">
      <h2>${player.display_name}</h2>
      <p class="muted">Login <code>${player.login}</code> · id <code>${player.id}</code></p>
    </section>
    ${panels.length === 0 && html`<section class="card"><p class="muted">No feature offers admin tools.</p></section>`}
    ${panels.map((panel) => html`<${FeaturePanel} key=${panel.feature} panel=${panel} player=${player} />`)}`;
}

// Loads a feature's panel module once and renders its PlayerPanel.
const modules = new Map();

function FeaturePanel({ panel, player }) {
  const [module, setModule] = useState(modules.get(panel.panel) || null);
  const [error, setError] = useState("");
  useEffect(() => {
    if (module) return;
    import(panel.panel)
      .then((m) => { modules.set(panel.panel, m); setModule(m); })
      .catch((e) => setError(`Can't load the panel: ${e.message}`));
  }, [panel.panel]);
  return html`
    <section class="card panel">
      <h2>${panel.title}</h2>
      ${error ? html`<p class="error">${error}</p>`
        : module ? html`<${module.PlayerPanel} player=${player} />`
        : html`<p class="muted">Loading…</p>`}
    </section>`;
}

render(html`<${Page} title="Admin" admin><${AdminArea} /><//>`, document.getElementById("app"));
