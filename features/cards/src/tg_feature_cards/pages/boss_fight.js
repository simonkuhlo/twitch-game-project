// The cards feature's Boss fight page in the admin area: what the boss fight does now, buttons to
// open, start, pause and cancel it, and who fights in the next one. It asks the server for the
// state every second; the setup only changes here.

import {
  html, useState, useEffect, useRef, api, ActionButton, DataTable, StatusPill, loadStyles, useLeaveGuard,
} from "/static/player.js";
import { ContenderEditor, restoreFighter, useOpenPicker } from "./contenders.js";

loadStyles("/f/cards/admin-tools.css");

const API = "/f/cards/api/admin/boss_fight";
const CATALOG = "/f/cards/api/admin/catalog";
const RANDOM = "/f/cards/api/admin/simulate/fighters";
const REFRESH_MS = 1000;

const PHASES = {
  none: ["", "No boss fight"],
  sign_up: ["running", "Sign-up is open"],
  waiting: ["running", "Waiting for the last duel replays"],
  fight: ["running", "The fight is running"],
  over: ["", "Over"],
};

const COLUMNS = [
  { key: "name", title: "Fighter", cell: (f) => f.name },
  { key: "character", title: "Character", cell: (f) => f.character },
  { key: "health", title: "Health", numeric: true, cell: (f) => health(f.health, f.max_health) },
];

const problemsOf = (e) => (Array.isArray(e.detail) ? e.detail.map((d) => d.msg || d) : [e.message]);

const health = (now, most) =>
  now === null ? "" : now > 0 ? `${Math.ceil(now)} / ${Math.ceil(most)}` : "dead";

const clock = (seconds) => {
  const whole = Math.ceil(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, "0")}`;
};

// The status, kept up to date, and a function that sends a command.
function useBossFight() {
  const [status, setStatus] = useState(null);
  const [error, setError] = useState("");
  const newest = useRef(0); // an answer that was overtaken by a later request doesn't count
  const ask = async (method, path) => {
    const request = ++newest.current;
    const answer = await api(method, path);
    if (request !== newest.current) return;
    setStatus(answer);
    setError("");
  };
  useEffect(() => {
    let timer;
    let left = false;
    const refresh = async () => {
      try {
        await ask("GET", API);
      } catch (e) {
        setError(e.message);
      }
      if (!left) timer = setTimeout(refresh, REFRESH_MS);
    };
    refresh();
    return () => { left = true; clearTimeout(timer); };
  }, []);
  const send = async (command) => {
    try {
      await ask("POST", `${API}/${command}`);
    } catch (e) {
      setError(e.message);
    }
  };
  return { status, error, send };
}

// Who fights in the next boss fight: `draft` is what the page shows, `save` stores it if it changed
// and says whether the server took it. `null` until it is loaded.
function useSetup() {
  const [catalog, setCatalog] = useState(null);
  const [saved, setSaved] = useState(null); // JSON of the setup as stored; "" if it has to be saved
  const [draft, setDraft] = useState(null);
  const [maxAllies, setMaxAllies] = useState(0);
  const [problems, setProblems] = useState([]);
  const dirty = useRef(false);
  dirty.current = draft !== null && saved !== null && saved !== "" && JSON.stringify(draft) !== saved;
  useLeaveGuard(() => dirty.current, () => "Discard the changes to the next boss fight?");

  useEffect(() => {
    Promise.all([api("GET", CATALOG), api("GET", `${API}/setup`)]).then(([all, stored]) => {
      const bosses = all.characters.filter((c) => c.kind === "boss");
      setCatalog({ ...all, bosses: { ...all, characters: bosses } });
      setMaxAllies(stored.max_allies);
      setProblems(stored.problems);
      if (bosses.length === 0) return;
      const { setup } = stored;
      // What is gone since it was saved is left out, so that it can be saved again.
      const boss = restoreFighter({ ...all, characters: bosses }, { name: "", ...(setup?.boss || { loadout: {} }) });
      const next = {
        boss: { character: boss.character, loadout: boss.loadout },
        allies: (setup?.allies || []).slice(0, stored.max_allies).map((ally) => restoreFighter(all, ally)),
      };
      setDraft(next);
      setSaved(setup && stored.problems.length === 0 ? JSON.stringify(next) : "");
    }).catch((e) => setProblems(problemsOf(e)));
  }, []);

  const changed = draft !== null && JSON.stringify(draft) !== saved;
  const save = async () => {
    if (!changed) return true;
    const sent = draft;
    try {
      await api("PUT", `${API}/setup`, sent);
      setSaved(JSON.stringify(sent));
      setProblems([]);
      return true;
    } catch (e) {
      setProblems(problemsOf(e));
      return false;
    }
  };
  return { catalog, draft, setDraft, maxAllies, problems, changed, save };
}

export function AdminPage() {
  const { status, error, send } = useBossFight();
  const setup = useSetup();
  if (!status) return error ? html`<section class="card"><p class="error">${error}</p></section>` : html`<p class="muted">Loading...</p>`;
  const { phase, paused, auto_paused: away, fighters } = status;
  const goesOn = ["sign_up", "waiting", "fight"].includes(phase);
  const [tone, text] = PHASES[phase];
  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">Boss fight${status.boss && `: ${status.boss}`}</h2>
        <${StatusPill} tone=${paused ? "" : tone}>${paused ? `${text} (paused)` : text}<//>
      </div>
      ${phase === "none" && html`
        <p class="muted">Set the fight up below. Opening the sign-up shows the reward to join. There are no duels until the fight is over.</p>`}
      ${phase === "over" && html`<p class="muted">The next one can be opened in a moment.</p>`}
      ${away && html`<p class="muted">Paused because you left the boss scene. It goes on when you are back, or with <i>Continue</i>.</p>`}
      ${status.seconds_left !== null && html`
        <p>${phase === "sign_up" ? "Starts in" : "Time left"} <b class="time-left">${clock(status.seconds_left)}</b></p>`}
      ${status.boss_health !== null && html`<p>Boss: <b>${health(status.boss_health, status.boss_max_health)}</b></p>`}
      <div class="row">
        ${phase === "none" && html`<${ActionButton} disabled=${!setup.draft} action=${async () => { if (await setup.save()) await send("open"); }}>Open sign-up<//>`}
        ${phase === "sign_up" && html`
          <${ActionButton} disabled=${fighters.length === 0} title=${fighters.length === 0 ? "Nobody has joined yet" : undefined}
            action=${() => send("start")}>Start now<//>`}
        ${goesOn && html`
          <${ActionButton} class="ghost" action=${() => send(paused ? "resume" : "pause")}>${paused ? "Continue" : "Pause"}<//>
          <${ActionButton} class="danger" confirm="Cancel this boss fight? Everybody gets their points back and keeps their cards."
            action=${() => send("cancel")}>Cancel fight<//>`}
      </div>
      ${error && html`<p class="error" role="alert">${error}</p>`}
    </section>
    ${phase !== "none" && html`
      <section class="card">
        <h2>Fighters <span class="muted small">${fighters.length} of ${status.places}</span></h2>
        <${DataTable} columns=${COLUMNS} rows=${fighters} empty="Nobody has joined yet." />
        ${status.allies.length > 0 && html`
          <h3>Allies</h3>
          <${DataTable} columns=${COLUMNS} rows=${status.allies} />`}
      </section>`}
    <${Setup} ...${setup} title=${phase === "none" ? "Who fights" : "Who fights next time"} />`;
}

function Setup({ title, catalog, draft, setDraft, maxAllies, problems, changed, save }) {
  const { pickerOf, close } = useOpenPicker();
  const complaints = problems.length > 0 && html`<ul class="error" role="alert">${problems.map((p) => html`<li>${p}</li>`)}</ul>`;
  if (!catalog) return complaints && html`<section class="card">${complaints}</section>`;
  if (!draft) return html`
    <section class="card">
      <h2>${title}</h2>
      <p>There is no boss yet. Create a card of the kind <i>Boss</i> in the card catalog, then restart the system.</p>
    </section>`;
  const { boss, allies } = draft;
  // Always from the latest state: a random ally arrives a moment later.
  const setAllies = (change) => setDraft((now) => ({ ...now, allies: change(now.allies) }));
  const updateAlly = (index, change) => setAllies((now) => now.map((ally, i) => (i === index ? { ...ally, ...change } : ally)));
  const random = async () => (await api("GET", `${RANDOM}?count=1`))[0];
  const addAlly = async () => {
    const ally = await random();
    const { name } = catalog.characters.find((c) => c.id === ally.character);
    setAllies((now) => (now.length < maxAllies ? [...now, { name, ...ally }] : now));
  };
  const actions = new Set(catalog.cards.filter((card) => card.action).map((card) => card.id));
  const acts = Object.values(boss.loadout).some((ids) => ids.some((id) => actions.has(id)));
  const named = allies.every((ally) => ally.name.trim());
  return html`
    <section class="card">
      <div class="row">
        <h2 class="grow">${title}</h2>
        <span class="muted" role="status">${changed ? "Not saved yet" : "Saved"}</span>
        <${ActionButton} class="ghost" disabled=${!changed || !named} action=${save}>Save<//>
      </div>
      <p class="muted">Any card can be used here, also unobtainable ones. <i>Open sign-up</i> saves this too.</p>
      ${complaints}
      <div class="sides">
        <div class="side">
          <div class="row"><h3>Viewers' side</h3><span class="muted small">${allies.length} of ${maxAllies} allies</span></div>
          <p class="muted small">Everybody who joins. Allies help them from the start, but the fight is lost when all viewers are dead.</p>
          ${allies.map((ally, i) => html`
            <${ContenderEditor} key=${i} contender=${ally} catalog=${catalog} ...${pickerOf(`ally/${i}`)}
              onChange=${(change) => updateAlly(i, change)}
              onRandomize=${async () => updateAlly(i, await random())}
              onRemove=${() => { close(); setAllies((now) => now.filter((_, j) => j !== i)); }} />`)}
          ${!named && html`<p class="error">Every ally needs a name.</p>`}
          ${allies.length < maxAllies && html`<div class="row"><${ActionButton} class="small" action=${addAlly}>Add an ally<//></div>`}
        </div>
        <div class="side">
          <div class="row"><h3>Boss</h3></div>
          <${ContenderEditor} label="Boss" contender=${boss} catalog=${catalog.bosses} ...${pickerOf("boss")}
            onChange=${(change) => setDraft((now) => ({ ...now, boss: { ...now.boss, ...change } }))} />
          ${!acts && html`<p class="notice">Without a weapon or another action card, the boss does nothing.</p>`}
        </div>
      </div>
    </section>`;
}
