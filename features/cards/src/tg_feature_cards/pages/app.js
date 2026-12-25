// The cards feature's player page, a tab per topic, each with an address of its own:
//
//   /f/cards/loadout/<character>   tabs/loadout.js     equip cards (?row=... the row being filled)
//   /f/cards/inventory             tabs/inventory.js   the cards the viewer owns
//   /f/cards/duels                 tabs/duels.js       their duels
//
// Uses the shared helpers of the player page (served by the game host at /static/) and this
// feature's API at /f/cards/api/. The tabs get the player's data (PlayerData in player_api.py)
// and `setData` for the new data a change is answered with.

import { html, render, useState, useEffect, useRef, api, navigate, pathBelow, useLocation, useRouter, Page } from "/static/player.js";
import { Loadout } from "./tabs/loadout.js";
import { Inventory } from "./tabs/inventory.js";
import { Duels } from "./tabs/duels.js";

const BASE = "/f/cards";
const TABS = [
  { key: "loadout", title: "Loadout", content: Loadout },
  { key: "inventory", title: "Inventory", content: Inventory },
  { key: "duels", title: "Duels", content: Duels },
];

function App() {
  useRouter(BASE);
  const { path } = useLocation();
  const [key, ...rest] = pathBelow(path, BASE);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api("GET", `${BASE}/api/player`).then(setData).catch((e) => setError(e.message));
  }, []);
  const tab = TABS.find((t) => t.key === key);
  useEffect(() => { if (!key) navigate(`${BASE}/${TABS[0].key}`, { replace: true }); }, [key]);
  const pageTitle = useRef(null); // set by <Page>; the name can be configured
  useEffect(() => {
    if (!tab || !data) return;
    pageTitle.current ??= document.title;
    document.title = `${tab.title} · ${pageTitle.current}`;
  }, [tab, data]);

  return html`
    <nav class="tab-links" aria-label="Trading card game">
      ${TABS.map((t) => html`<a href=${`${BASE}/${t.key}`} aria-current=${t === tab ? "page" : undefined}>${t.title}</a>`)}
    </nav>
    ${error ? html`<p class="error" role="alert">${error}</p>`
      : !data ? html`<p class="muted">Loading your cards…</p>`
      : tab ? html`<${tab.content} data=${data} setData=${setData} base=${`${BASE}/${tab.key}`} rest=${rest} />`
      : key && html`<section class="card"><p>There is no such page. <a href=${`${BASE}/loadout`}>Go to your loadout</a>.</p></section>`}`;
}

render(html`<${Page} feature="cards" title="Trading card game" wide><${App} /><//>`, document.getElementById("app"));
