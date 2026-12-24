// The guided setup of the cards feature (/admin/setup/cards, opened from the manager): get cards,
// make a pack redeemable, open a test pack. Like the manager's setup it remembers nothing: what is
// done is read from the collections and rewards, so a reload or a restart loses nothing.
// It uses the API of the Card catalog page (collections/) and of the simulators.

import { html, useState, useEffect, useCallback, api, restartSystem, ActionButton, loadStyles } from "/static/player.js";
import { Status, Wizard, useProblem } from "/static/common/wizard.js";
import { NumberField } from "./fields.js";
import { NewCollection } from "./catalog.js";
import { Refusal, useSave } from "./catalog/saving.js";
import { API, ImportCollection, errorText } from "./catalog/sharing.js";

loadStyles("/f/cards/admin-tools.css");

const CATALOG = "/admin/f/cards/catalog";

/** Everything a step gets. `list`: the answer of GET /collections. `packs`: those of the enabled
 * collections with their reward, and the `rewards` answer they are from. `missing`: what the enabled
 * collections still lack. `restartNeeded`: something saved isn't running yet. */
const STEPS = [
  { key: "cards", title: "Get cards", component: CardsStep, done: ({ list }) => list.ready },
  { key: "reward", title: "Make a pack redeemable", component: RewardStep,
    done: ({ packs }) => packs.some((p) => (p.reward || p.others.length > 0) && !p.rewards.restart_needed) },
  { key: "test", title: "Open a test pack", component: TestStep, done: ({ played }) => played !== null },
];

export function SetupPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [played, setPlayed] = useState(null);

  const reload = useCallback(async () => {
    try {
      const list = await api("GET", API);
      const usable = list.collections.filter((c) => c.enabled && !c.error);
      const answers = await Promise.all(usable.map((c) => api("GET", `${API}/${c.id}/rewards`)));
      setData({
        list,
        packs: answers.flatMap((rewards, i) =>
          rewards.packs.map((pack) => ({ ...pack, rewards, url: `${API}/${usable[i].id}/rewards` }))),
        missing: [
          !usable.some((c) => c.characters > 0) && "a character card",
          !usable.some((c) => c.packs > 0) && "a pack",
        ].filter(Boolean),
        restartNeeded: list.collections.some((c) => c.restart_needed) || answers.some((r) => r.restart_needed),
      });
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, []);
  useEffect(() => { reload(); }, [reload]);

  if (error) return html`
    <section class="card">
      <p class="error">${error}</p>
      <${ActionButton} class="ghost" action=${reload}>Try again<//>
    </section>`;
  if (!data) return html`<p class="muted">Loading…</p>`;
  return html`<${Wizard} steps=${STEPS} props=${{ ...data, played, setPlayed, reload }} />`;
}

/** Offers the restart that makes the saved changes work, and goes on when the game is back. */
function Restart({ list, reload, children }) {
  const [problem, guarded] = useProblem();
  return html`
    <${Status} tone="warn">
      <span class="grow">${children} The game uses it after a restart, which takes a few seconds.</span>
      <${ActionButton} action=${guarded(async () => { await restartSystem(); await reload(); })}
        confirm=${list.set_up ? "Restart the system now? The game and the overlay stop for a few seconds." : null}>
        Restart now<//>
    <//>
    ${problem && html`<${Status} tone="bad">${problem}<//>`}`;
}

// --- 1. cards -----------------------------------------------------------------------------------

function CardsStep({ list, missing, restartNeeded, reload }) {
  const [message, setMessage] = useState("");
  const [problem, guarded] = useProblem();
  const complete = missing.length === 0;
  const imported = async ({ replaced }, name) => {
    setMessage(`${name} was ${replaced ? "updated" : "installed"}.`);
    await reload();
  };
  return html`
    <p>The card game comes <b>without any cards</b>. Cards belong to <b>collections</b>: files that somebody made
      and shared, or that you make yourself. You need at least one collection with a character and a pack.</p>
    ${list.ready && !restartNeeded && html`<${Status} tone="ok">You have cards to play with.<//>`}
    ${complete && restartNeeded && html`<${Restart} list=${list} reload=${reload}>${message || "Your collections have changed."}<//>`}
    ${list.collections.length > 0 && html`
      <h4>Your collections</h4>
      <ul class="setup-collections">
        ${list.collections.map((c) => html`
          <li key=${c.id}>
            <a href=${`${CATALOG}/${c.id}/cards`}>${c.name}</a>
            <span class="muted">${c.error ? "can't be read" : `${c.cards} cards, ${c.packs} packs`}</span>
            ${!c.enabled && !c.error && html`
              <${ActionButton} class="small ghost" action=${guarded(async () => {
                await api("PUT", `${API}/${c.id}/enabled`, { enabled: true });
                await reload();
              })}>Enable<//>`}
          </li>`)}
      </ul>
      ${!complete && html`
        <${Status} tone="warn">Still missing in the enabled collections: ${missing.join(" and ")}. Click a collection
          to add it, then come back to this page.<//>`}`}
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    <h4>${complete ? "Add another collection" : "Do you have a collection to import?"}</h4>
    <${ImportCollection} onImported=${imported} open=${!complete} />
    <h4>${complete ? "" : "No? "}Make your own</h4>
    <p class="muted">Give it a name. Then the Card catalog opens, where you add a character and a pack.
      ${!complete && " Afterwards, come back with the first entry of the menu."}</p>
    <${NewCollection} base=${CATALOG} />`;
}

// --- 2. a reward --------------------------------------------------------------------------------

function RewardStep({ list, packs, reload }) {
  const [chosen, setChosen] = useState(null);
  const pack = packs.find((p) => p.id === chosen) ?? packs[0];
  if (!pack) return html`<p>There is no pack yet. Get cards first.</p>`;
  const redeemable = packs.filter((p) => p.reward);
  return html`
    <p>Viewers open a pack by redeeming a reward with their channel points. The game creates the reward on Twitch
      by itself.</p>
    <p class="muted">Without Twitch, or if your channel has no channel points, skip this step. You can set rewards on
      each pack's page in the Card catalog at any time.</p>
    ${pack.rewards.restart_needed
      ? html`<${Restart} list=${list} reload=${reload}>The rewards are saved.<//>`
      : redeemable.length > 0 && html`
        <${Status} tone="ok">Redeemable: ${redeemable.map((p) => `${p.name} (${p.reward.cost} points)`).join(", ")}<//>`}
    ${pack.rewards.locked ? html`
      <${Status} tone="warn">The rewards come from a local config file or an environment variable; change them there.<//>`
    : html`
      ${packs.length > 1 && html`
        <label class="input">Pack
          <select value=${pack.id} onChange=${(e) => setChosen(e.currentTarget.value)}>
            ${packs.map((p) => html`<option key=${p.id} value=${p.id}>${p.name}</option>`)}
          </select>
        </label>`}
      <${RewardForm} key=${`${pack.id}:${pack.rewards.version}`} pack=${pack} reload=${reload} />`}`;
}

function RewardForm({ pack, reload }) {
  const start = pack.reward ?? pack.suggested;
  const [title, setTitle] = useState(start.title);
  const [cost, setCost] = useState(start.cost);
  const [result, save] = useSave();
  const changed = !pack.reward || title !== pack.reward.title || cost !== pack.reward.cost;
  const submit = async () => {
    const reward = { ...start, title, cost };
    const saved = await save("PUT", pack.url, { rewards: { [pack.id]: reward }, version: pack.rewards.version });
    if (saved) await reload();
  };
  // The problems' paths start with the pack's id.
  const shown = result && { ...result, problems: (result.problems ?? []).map((p) => ({ ...p, path: p.path.slice(1) })) };
  return html`
    <label class="input">Title
      <input maxlength=${pack.rewards.title_limit} value=${title} onInput=${(e) => setTitle(e.currentTarget.value)} />
    </label>
    <label class="input">Cost in channel points
      <${NumberField} min="1" step="1" value=${cost} onChange=${setCost} />
    </label>
    <${Refusal} result=${shown} onReload=${reload} />
    <${ActionButton} action=${submit} disabled=${!changed || !title.trim() || cost === null}>Save reward<//>`;
}

// --- 3. a test pack -----------------------------------------------------------------------------

function TestStep({ list, packs, played, setPlayed }) {
  const [chosen, setChosen] = useState(null);
  const [problem, setProblem] = useState("");
  const pack = packs.find((p) => p.id === chosen) ?? packs[0];
  if (!list.ready || !pack) return html`<p>There are no cards to open yet. Finish the first step.</p>`;
  const play = async () => {
    setProblem("");
    try {
      setPlayed(await api("POST", "/f/cards/api/admin/simulate/pack", { pack: pack.id, viewer: "Test" }));
    } catch (e) {
      setProblem(errorText(e));
    }
  };
  return html`
    <p>Open a pack and watch the overlay in OBS. It is only a test: nobody receives the cards.</p>
    ${packs.length > 1 && html`
      <label class="input">Pack
        <select value=${pack.id} onChange=${(e) => setChosen(e.currentTarget.value)}>
          ${packs.map((p) => html`<option key=${p.id} value=${p.id}>${p.name}</option>`)}
        </select>
      </label>`}
    <${ActionButton} action=${play}>Open a test pack<//>
    ${problem && html`<${Status} tone="bad">${problem}<//>`}
    ${played && html`
      <${Status} tone="ok">Opened ${played.pack}: ${played.cards.join(", ")}.<//>
      <p class="muted">Nothing on the overlay? In OBS, show a scene that has it.</p>
      <p><b>The card game is set up.</b> You can close this page and go back to the manager.</p>`}`;
}
