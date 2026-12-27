// The channel point reward of a pack: whether and for how much viewers can open it. Rewards are
// kept in the feature's config file, not in the collection, so they have their own Save. The API is
// in collections/rewards_api.py.

import { html, useState, useEffect, api, ActionButton } from "/static/player.js";
import { NumberField } from "../fields.js";
import { EditorHead, Refusal, useDraft, useSave } from "./saving.js";
import { errorText } from "./sharing.js";

const FIRST_COLOR = "#9147FF"; // look-ok: Twitch's purple, saved in the reward, for the streamer to change

/** What opens the packs of the collection: `{ data, error, load }`. Loads again when the
 * collection was. */
export function useRewards(loaded) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const load = () => api("GET", `${loaded.url}/rewards`)
    .then((next) => { setData(next); setError(""); })
    .catch((e) => setError(errorText(e)));
  useEffect(() => { load(); }, [loaded.versions]);
  return { data, error, load };
}

/** `id`: of the pack, with the collection. */
export function RewardEditor({ id, loaded }) {
  const { data, error, load } = useRewards(loaded);
  const pack = data?.packs.find((p) => p.id === id);
  if (error) return html`
    <section class="card" id="pack-reward">
      <h2>Reward</h2>
      <p class="error">${error}</p>
      <${ActionButton} class="ghost" action=${load}>Try again<//>
    </section>`;
  if (!pack) return html`<p class="muted">Loading…</p>`;
  return html`<${Editor} pack=${pack} data=${data} load=${load} loaded=${loaded} />`;
}

function Editor({ pack, data, load, loaded }) {
  // In an object, since a draft can't be null (no reward).
  const { draft, setDraft, changed, discard } = useDraft({ reward: pack.reward }, "the reward");
  const [result, save, clear] = useSave();
  const { reward } = draft;
  const set = (next) => setDraft({ reward: next });
  const edit = (key) => (value) => set({ ...reward, [key]: value });
  const text = (key) => (e) => edit(key)(e.target.value);
  const incomplete = reward && (!reward.title.trim() || reward.cost === null);
  const submit = async () => {
    if (await save("PUT", `${loaded.url}/rewards`, { rewards: { [pack.id]: reward }, version: data.version })) await load();
  };
  // The problems' paths start with the pack's id.
  const shown = result && { ...result, problems: (result.problems || []).map((p) => ({ ...p, path: p.path.slice(1) })) };
  return html`
    <section class="card" id="pack-reward" aria-label="Reward">
      <${EditorHead} title="Reward" changed=${changed} saveLabel="Save reward" disabled=${incomplete || data.locked}
        onSave=${submit} onDiscard=${() => { discard(); clear(); }} />
      <p class="muted">Viewers open the pack by redeeming its reward. The game creates it on Twitch itself; it is
        not part of an exported collection.</p>
      ${data.locked && html`<p class="notice">The rewards come from a local config file or an environment variable; change them there.</p>`}
      ${!loaded.enabled && html`<p class="notice">The collection is not enabled: redeeming one of its packs is refunded.</p>`}
      ${data.restart_needed && html`<p class="notice">Saved rewards aren't running yet: restart the system in the manager.</p>`}
      <${Refusal} result=${shown && { ...shown, outcome: "invalid" }}>
        ${shown?.outcome === "stale" && html`<${ActionButton} class="ghost" action=${async () => { clear(); await load(); }}>Load again and keep my changes<//>`}
      <//>
      <fieldset disabled=${data.locked}>
        <label class="check"><input type="checkbox" checked=${reward !== null} onChange=${(e) => set(e.target.checked ? pack.reward || pack.suggested : null)} /> Redeemable</label>
        ${pack.others.length > 0 && html`<p class="muted small">Also opened by ${pack.others.join(", ")} (edit in the manager's settings).</p>`}
        ${!reward && !pack.others.length && html`<p class="notice">Viewers can't open this pack.</p>`}
        ${reward && html`
          <div class="fields">
            <label>Title</label>
            <input aria-label="Reward title" maxlength=${data.title_limit} value=${reward.title} onInput=${text("title")} />
            <label>Cost</label>
            <${NumberField} aria-label="Cost" min="1" step="1" value=${reward.cost} onChange=${edit("cost")} />
            <label>Description</label>
            <input aria-label="Reward description" maxlength=${data.prompt_limit} value=${reward.prompt} onInput=${text("prompt")} />
            <label>Cooldown (s)</label>
            <${NumberField} aria-label="Cooldown" min="1" step="1" placeholder="None" value=${reward.cooldown_seconds} onChange=${edit("cooldown_seconds")} />
            <label>Color</label>
            <span class="row">
              <label class="check"><input type="checkbox" checked=${reward.background_color !== null}
                onChange=${(e) => edit("background_color")(e.target.checked ? FIRST_COLOR : null)} /> Own color</label>
              ${reward.background_color !== null && html`
                <input type="color" aria-label="Reward color" value=${reward.background_color} onInput=${text("background_color")} />`}
            </span>
          </div>`}
      </fieldset>
    </section>`;
}
