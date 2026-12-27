// The packs of a collection: the list, and one pack with its contents and its reward. The two are
// saved separately, since the reward is kept in the game's config, not in the collection.

import { html, useState, navigate, Choice, DataTable, SearchBox } from "/static/player.js";
import { NumberField } from "../fields.js";
import { RewardEditor, useRewards } from "./reward.js";
import { availabilityOf } from "./availability.js";
import { EditorHead, Refusal, slug, useDraft, useSave } from "./saving.js";
import { ImageField } from "./sharing.js";

const isObtainable = (card, rarities) => availabilityOf(card, rarities) !== "unobtainable";

const drops = (pack, card, rarities) => isObtainable(card, rarities) && ((!pack.cards?.length && !pack.kinds?.length)
  || (pack.cards || []).includes(card.id) || (pack.kinds || []).includes(card.kind));

const percent = (weight, weights) => {
  const total = Object.values(weights).reduce((sum, w) => sum + (w || 0), 0);
  return total > 0 && weight > 0 ? `${((100 * weight) / total).toFixed(1).replace(/\.0$/, "")} %` : "never";
};

export function PackList({ base, loaded }) {
  const { data, error } = useRewards(loaded);
  const { packs = [], cards = [], rarities } = loaded.collection;
  const price = (pack) => {
    const info = data?.packs.find((p) => p.id === `${loaded.id}/${pack.id}`);
    if (!info) return "";
    const ways = [info.reward && `${info.reward.cost} points`, ...info.others].filter(Boolean);
    return ways.length ? ways.join(", ") : html`<span class="notice">Viewers can't open it</span>`;
  };
  const columns = [
    { key: "name", title: "Name", cell: (p) => html`<a href=${`${base}/packs/${p.id}`}>${p.name}</a>` },
    { key: "cards", title: "Different cards", numeric: true, cell: (p) => cards.filter((c) => drops(p, c, rarities) && p.rarities?.[c.rarity] > 0).length },
    { key: "price", title: "Opened with", cell: price },
  ];
  return html`
    <section class="card">
      <nav class="row tab-links" aria-label="New pack"><a href=${`${base}/new/pack`}>New pack</a></nav>
      ${error && html`<p class="error">What opens the packs can't be shown: ${error}</p>`}
      ${data?.restart_needed && html`<p class="notice">Saved rewards aren't running yet: restart the system in the manager.</p>`}
      <${DataTable} columns=${columns} rows=${packs} empty="No packs yet." />
    </section>`;
}

export function PackEditor({ id, ...rest }) {
  const { loaded } = rest;
  const packs = loaded.collection.packs || [];
  if (!id) return html`
    <${Editor} initial=${blank(loaded.collection)} version=${null} ...${rest} />
    <section class="card"><h2>Reward</h2><p class="muted">Create the pack first. Then you can let viewers open it with channel points here.</p></section>`;
  const pack = packs.find((p) => p.id === id);
  if (!pack) return html`<section class="card"><p class="muted">There is no such pack.</p></section>`;
  const version = loaded.versions.packs[id];
  return html`
    <${Editor} key=${version} initial=${pack} version=${version} ...${rest} />
    <${RewardEditor} key="reward" id=${`${loaded.id}/${id}`} loaded=${loaded} />`;
}

function Editor({ initial, version, base, loaded, setImages, reload, onSaved }) {
  const isNew = version === null;
  const [start] = useState(initial);
  const { draft: pack, setDraft, changed, discard, generation, leave } = useDraft(start, "the pack");
  const [result, save, clear] = useSave();
  const [ownId, setOwnId] = useState(false);
  const { packs = [], cards = [], rarities = {} } = loaded.collection;
  const update = (values) => setDraft((now) => ({ ...now, ...values }));
  const rename = (name) => update(isNew && !ownId ? { name, id: slug(name, packs.map((p) => p.id)) } : { name });
  const url = `${loaded.url}/packs/${encodeURIComponent(pack.id)}`;
  const submit = async () => {
    if (!await save("PUT", url, { item: pack, version })) return;
    leave();
    await reload();
    if (isNew) navigate(`${base}/packs/${pack.id}`, { replace: true });
    await onSaved(`${pack.name} was ${isNew ? "created" : "saved"}.`);
  };
  const remove = async () => {
    if (!window.confirm(`Delete the pack ${start.name}?`)) return;
    if (!await save("DELETE", `${url}?${new URLSearchParams({ version })}`)) return;
    leave();
    if (navigate(`${base}/packs`)) await onSaved(`${start.name} was deleted.`);
    else await reload();
  };
  const toReward = () => document.getElementById("pack-reward")?.scrollIntoView({ behavior: "smooth" });
  return html`
    <section class="card">
      <${EditorHead} title=${isNew ? "New pack" : start.name} changed=${changed} isNew=${isNew} disabled=${!pack.id}
        saveLabel=${isNew ? "Create" : "Save"} onSave=${submit} onDiscard=${() => { discard(); clear(); }}>
        ${!isNew && html`<button class="danger" onClick=${remove}>Delete</button>`}
      <//>
      <${Refusal} result=${result} onReload=${async () => { leave(); await reload(); }}>
        ${!isNew && result?.message?.includes("which would be gone") && html`<button class="ghost" onClick=${toReward}>Go to its reward</button>`}
      <//>
      <div key=${generation}>
        <div class="fields">
          <label>Name</label>
          <input aria-label="Name" value=${pack.name} onInput=${(e) => rename(e.target.value)} />
          <label>Id</label>
          ${isNew
            ? html`<input aria-label="Id" pattern="[a-z0-9_]+" value=${pack.id} onInput=${(e) => { setOwnId(true); update({ id: e.target.value }); }} />
              <span class="hint">a–z, 0–9 and _. Rewards refer to it, so it can't be changed later.</span>`
            : html`<code>${pack.id}</code>`}
          <label>Image</label>
          <${ImageField} loaded=${loaded} images=${loaded.images} setImages=${setImages} label="Image" value=${pack.image} onChange=${(image) => update({ image })} />
        </div>
        <${Amounts} amounts=${pack.amounts} onChange=${(amounts) => update({ amounts })} />
        <${Chances} pack=${pack} cards=${cards} rarities=${rarities} onChange=${(next) => update({ rarities: next })} />
        <${Contents} pack=${pack} cards=${cards} rarities=${rarities} kinds=${loaded.kind_names} update=${update} />
      </div>
    </section>`;
}

function Amounts({ amounts, onChange }) {
  const [count, setCount] = useState(null);
  const rows = Object.keys(amounts);
  const canAdd = Number.isInteger(count) && count > 0 && !(count in amounts);
  return html`
    <h3>How many cards</h3>
    <table class="compact">
      <thead><tr><th>Cards</th><th>Weight</th><th class="num">Chance</th><th></th></tr></thead>
      <tbody>
        ${rows.map((key) => html`
          <tr key=${key}>
            <td>${key}</td>
            <td><${NumberField} class="count" aria-label=${`Weight of ${key} cards`} min="0" value=${amounts[key]} onChange=${(weight) => onChange({ ...amounts, [key]: weight })} /></td>
            <td class="num">${percent(amounts[key], amounts)}</td>
            <td class="num"><button class="small ghost" title=${`Remove ${key} cards`} disabled=${rows.length === 1}
              onClick=${() => onChange(Object.fromEntries(Object.entries(amounts).filter(([k]) => k !== key)))}>×</button></td>
          </tr>`)}
      </tbody>
    </table>
    <div class="row">
      <${NumberField} class="count" aria-label="Number of cards" min="1" step="1" placeholder="e.g. 3" value=${count} onChange=${setCount} />
      <button class="ghost" disabled=${!canAdd} onClick=${() => { onChange({ ...amounts, [count]: 1 }); setCount(null); }}>Add this number of cards</button>
    </div>`;
}

function Chances({ pack, cards, rarities, onChange }) {
  const weights = pack.rarities || {};
  const keys = [...new Set([...Object.keys(rarities), ...Object.keys(weights)])];
  const set = (key, weight) => {
    const next = { ...weights, [key]: weight };
    if (weight === null) delete next[key];
    onChange(next);
  };
  return html`
    <h3>How rare each card is</h3>
    <table class="compact">
      <thead><tr><th>Rarity</th><th>Weight</th><th class="num">Chance</th><th class="num">Different cards</th></tr></thead>
      <tbody>
        ${keys.map((key) => {
          const name = rarities[key]?.name || key;
          const there = cards.filter((c) => c.rarity === key && drops(pack, c, rarities)).length;
          return html`
            <tr key=${key}>
              <td><span class="dot" style=${{ background: rarities[key]?.color || "var(--muted)" }}></span> ${name}</td>
              <td><${NumberField} class="count" aria-label=${`Weight of ${name}`} min="0" placeholder="never" value=${weights[key]} onChange=${(weight) => set(key, weight)} /></td>
              <td class="num">${percent(weights[key], weights)}</td>
              <td class="num">${there === 0 && weights[key] > 0 ? html`<span class="error">none: can't be saved</span>` : there}</td>
            </tr>`;
        })}
      </tbody>
    </table>`;
}

function Contents({ pack, cards, rarities, kinds, update }) {
  const listed = pack.cards || [];
  const listedKinds = pack.kinds || [];
  const [chosen, setChosen] = useState(false); // "only some", but none ticked yet
  const [query, setQuery] = useState("");
  const some = chosen || listed.length > 0 || listedKinds.length > 0;
  const toggle = (key, now, value, on) => { setChosen(true); update({ [key]: on ? [...now, value] : now.filter((v) => v !== value) }); };
  const shown = cards.filter((c) => (isObtainable(c, rarities) || listed.includes(c.id)) && `${c.name} ${c.id}`.toLowerCase().includes(query.trim().toLowerCase()));
  return html`
    <h3>Which cards</h3>
    <div class="row">
      <${Choice} label="Which cards" value=${some ? "some" : "all"} options=${[["all", "Every card of the collection"], ["some", "Only some"]]}
        onChange=${(value) => { setChosen(value === "some"); if (value === "all") update({ cards: [], kinds: [] }); }} />
      ${some && Object.entries(kinds).map(([kind, name]) => html`
        <label class="check"><input type="checkbox" aria-label=${`Every ${name}`} checked=${listedKinds.includes(kind)}
          onChange=${(e) => toggle("kinds", listedKinds, kind, e.target.checked)} /> Every ${name}</label>`)}
    </div>
    ${some && html`
      <div class="row">
        <${SearchBox} value=${query} placeholder="Search cards" onSearch=${setQuery} />
        <span class="muted">${listed.length + listedKinds.length === 0 ? "None ticked: every card" : `${cards.filter((c) => drops(pack, c, rarities)).length} cards`}</span>
      </div>
      <div class="pick-cards">
        ${shown.map((card) => {
          const byKind = listedKinds.includes(card.kind);
          return html`
            <label class="check" key=${card.id}><input type="checkbox" checked=${byKind || listed.includes(card.id)} disabled=${byKind && !listed.includes(card.id)}
              onChange=${(e) => toggle("cards", listed, card.id, e.target.checked)} /> ${card.name}${!isObtainable(card, rarities) && html` <span class="muted small">(unobtainable)</span>`}</label>`;
        })}
      </div>`}`;
}

function blank({ packs = [], cards = [], rarities = {} }) {
  const used = Object.keys(rarities).filter((key) => cards.some((c) => c.rarity === key && isObtainable(c, rarities)));
  return {
    id: slug("New pack", packs.map((p) => p.id)), name: "New pack", amounts: { 1: 1 },
    rarities: Object.fromEntries(used.map((key) => [key, 1])), image: null,
  };
}
