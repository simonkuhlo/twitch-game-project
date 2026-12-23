// The Card catalog page's Rewards tab: which packs of a collection viewers can open with channel
// points. Rewards are kept in the feature's config file, not in the collection, so this tab has
// its own Save. The API is in collections/rewards_api.py.

import { html, useState, useEffect, api, ActionButton } from "/static/player.js";
import { NumberField } from "./fields.js";
import { API, errorText } from "./sharing.js";

const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Stays mounted while another tab is open (`shown` is false), so nothing typed is lost.
// `drafts`: pack id -> changed reward (null: none); `revision`: loads again with each.
export function Rewards({ id, enabled, revision, shown, drafts, setDrafts, setUnopened }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [result, setResult] = useState(null);
  const url = `${API}/${id}/rewards`;

  const load = async () => {
    try {
      const next = await api("GET", url);
      setData(next);
      setError("");
      setUnopened(next.packs.filter((pack) => !pack.reward && !pack.others.length).length);
      const ids = next.packs.map((pack) => pack.id); // a pack may have been deleted
      setDrafts((now) => Object.fromEntries(Object.entries(now).filter(([key]) => ids.includes(key))));
    } catch (e) {
      setError(errorText(e));
    }
  };
  useEffect(() => { load(); }, [revision]);

  if (!shown) return null;
  if (error) return html`
    <section class="card">
      <p class="error">${error}</p>
      <${ActionButton} class="ghost" action=${load}>Try again<//>
    </section>`;
  if (!data) return html`<p class="muted">Loading…</p>`;

  const changed = Object.keys(drafts).length > 0;
  const incomplete = Object.values(drafts).some((reward) => reward && (!reward.title.trim() || reward.cost === null));
  const set = (pack) => (reward) => {
    const { [pack.id]: _, ...others } = drafts;
    setDrafts(same(reward, pack.reward) ? others : { ...others, [pack.id]: reward });
  };
  const save = async () => {
    try {
      const saved = await api("PUT", url, { rewards: drafts, version: data.version });
      setResult(saved);
      if (saved.outcome === "saved") { setDrafts({}); await load(); }
    } catch (e) {
      setResult({ outcome: "invalid", message: errorText(e), problems: [] });
    }
  };
  const loadAgain = async () => { setResult(null); await load(); };
  return html`
    <section class="card rewards">
      <div class="row">
        <h3 class="grow">Channel point rewards</h3>
        ${changed && html`<span class="muted">Unsaved changes</span>`}
        <button class="ghost" disabled=${!changed} onClick=${() => { setDrafts({}); setResult(null); }}>Discard</button>
        <${ActionButton} action=${save} disabled=${!changed || incomplete || data.locked}>Save rewards<//>
      </div>
      <p class="muted">Viewers open a pack by redeeming its reward. The game creates the rewards on Twitch
        itself; they are not part of an exported collection.</p>
      ${data.locked && html`<p class="notice">The rewards come from a local config file or an environment variable; change them there.</p>`}
      ${!enabled && html`<p class="notice">The collection is not enabled: redeeming one of its packs is refunded.</p>`}
      ${data.restart_needed && html`<p class="notice">Saved rewards aren't running yet: restart the system in the manager.</p>`}
      ${result?.message && html`<p class="error" role="alert">${result.message}</p>`}
      ${result?.outcome === "stale" && html`<${ActionButton} class="ghost" action=${loadAgain}>Load again and keep my changes<//>`}
      ${!data.packs.length && html`<p class="muted">The collection has no packs yet. Add one under <b>Packs, rarities and credits</b> and save.</p>`}
      <fieldset disabled=${data.locked}>
        ${data.packs.map((pack) => html`
          <${PackReward} key=${pack.id} pack=${pack} set=${set(pack)} limits=${data}
            reward=${pack.id in drafts ? drafts[pack.id] : pack.reward}
            problems=${(result?.problems || []).filter((p) => p.path[0] === pack.id)} />`)}
      </fieldset>
    </section>`;
}

function PackReward({ pack, reward, set, limits, problems }) {
  const edit = (key) => (value) => set({ ...reward, [key]: value });
  const text = (key) => (e) => edit(key)(e.target.value);
  const input = (label) => `${label} for ${pack.name}`; // several packs are on the page
  return html`
    <section class="pack-reward" aria-label=${pack.name}>
      <div class="row">
        <h3 class="grow">${pack.name} <code class="muted small">${pack.id}</code></h3>
        <label><input type="checkbox" checked=${reward !== null}
          onChange=${(e) => set(e.target.checked ? pack.reward || pack.suggested : null)} /> Redeemable</label>
      </div>
      ${pack.others.length > 0 && html`<p class="muted small">Also opened by ${pack.others.join(", ")} (edit in the manager's settings).</p>`}
      ${!reward && !pack.others.length && html`<p class="notice small">Viewers can't open this pack.</p>`}
      ${problems.length > 0 && html`<ul class="error">${problems.map((p) => html`<li>${p.path.slice(1).join(".")}: ${p.message}</li>`)}</ul>`}
      ${reward && html`
        <div class="fields">
          <label>Title</label>
          <input aria-label=${input("Title")} maxlength=${limits.title_limit} value=${reward.title} onInput=${text("title")} />
          <label>Cost</label>
          <${NumberField} aria-label=${input("Cost")} min="1" step="1" value=${reward.cost} onChange=${edit("cost")} />
          <label>Description</label>
          <input aria-label=${input("Description")} maxlength=${limits.prompt_limit} value=${reward.prompt} onInput=${text("prompt")} />
        </div>
        <details open=${reward.cooldown_seconds !== null || reward.background_color !== null || undefined}>
          <summary>More</summary>
          <div class="fields">
            <label>Cooldown (s)</label>
            <${NumberField} aria-label=${input("Cooldown")} min="1" step="1" placeholder="None" value=${reward.cooldown_seconds}
              onChange=${edit("cooldown_seconds")} />
            <label>Color</label>
            <span class="row">
              <label><input type="checkbox" aria-label=${input("Own color")} checked=${reward.background_color !== null}
                onChange=${(e) => edit("background_color")(e.target.checked ? "#9147FF" : null)} /> Own color</label>
              ${reward.background_color !== null && html`
                <input type="color" aria-label=${input("Color")} value=${reward.background_color} onInput=${text("background_color")} />`}
            </span>
          </div>
        </details>`}
    </section>`;
}
