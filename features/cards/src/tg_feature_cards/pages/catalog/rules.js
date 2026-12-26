// The rule builder: what a card does in combat, as sentences to fill in. It edits the rules and
// effects as they are in the collection file (domain/rules.py) and keeps every key it doesn't
// show. Only what can work is offered: options depend on the trigger and the kind of card. The
// server checks everything again.
//
// `context`: { kind, weapon_types, fire_modes, options } of the card; `options` are the
// triggers, stats and targets there are (rule_options of the API). In the passive of an action card
// it also has `limited`: what it does concerns only that card, unless it says `any_weapon`.

import { html, useState, Choice } from "/static/player.js";
import { NumberField } from "../fields.js";

// Texts for the values of the API; one without a text is shown as it is.
const TRIGGERS = {
  combat_start: "the fight starts",
  before_attack: "they are about to attack",
  after_attack: "they have attacked",
  hit: "they hit",
  miss: "they miss",
  crit: "they hit critically",
  incoming_hit: "a normal hit is about to land on them",
  incoming_crit: "a critical hit is about to land on them",
  damage_taken: "they took damage and survived",
  lethal_damage: "they are about to die",
};
const STATS = {
  max_health: "max health",
  accuracy: "accuracy (%)",
  crit_chance: "crit chance (%)",
  action_rate: "seconds between actions",
  threat: "threat",
  damage: "weapon damage",
  weapon_accuracy: "weapon accuracy (%)",
  crit_multiplier: "weapon crit multiplier",
  cycle_time: "cycle time of cards (s)",
  reload_time: "weapon reload time (s)",
};
const WHO = { self: "themselves", allies: "every teammate", enemies: "every enemy", all: "everyone" }; // to heal or damage
const TARGETS = { self: "their own", allies: "every teammate's", enemies: "every enemy's", all: "everyone's" };
const EFFECTS = { modify: "change", reset: "remove the stacks", set_health: "set their health to", heal: "heal", damage: "damage",
  set_targeting: "prefer to attack", block: "block the hit" };
export const PREFERENCES = {
  none: "nobody in particular",
  lowest_health: "who has the least health left",
  highest_health: "who has the most health left",
  last_target: "whom they attacked last",
  most_damage: "who hurt them the most",
};

const newEffect = { modify: { type: "modify", stat: "crit_chance", add: 1 }, reset: { type: "reset", stack: "" },
  set_health: { type: "set_health", health: 1 }, heal: { type: "heal", amount: 10 }, damage: { type: "damage", amount: 10, target: "enemies" }, set_targeting: { type: "set_targeting", prefer: "lowest_health" }, block: { type: "block" } };
// An action card that is no weapon never attacks, so its passive starts with the weapons.
const anyWeapon = ({ limited, kind }) => (limited && kind === "action" ? { any_weapon: true } : {});
const newModify = (context) => ({ ...newEffect.modify, ...anyWeapon(context) });
const newRule = (context) => ({ on: "hit", ...anyWeapon(context), effects: [newModify(context)] });
const isAction = (kind) => kind === "weapon" || kind === "action";
const own = (kind) => (kind === "weapon" ? "weapon" : "card");

const without = (object, ...keys) => Object.fromEntries(Object.entries(object).filter(([key]) => !keys.includes(key)));
/** Sets `key`, or removes it for a value that means "not set". */
const put = (object, key, value) => (value === undefined || value === false || value === "" ? without(object, key) : { ...object, [key]: value });
export const withText = (keys, texts) => keys.map((key) => [key, texts[key] || key]);
const filters = (item) => (item.weapon_types?.length || 0) + (item.fire_modes?.length || 0) > 0;

/** Whether an effect can work with the trigger. Everybody starts with full health, whatever
 * happened to it before. */
const canBe = (type, on, options) =>
  (type !== "block" || options.blockable.includes(on)) && (!["heal", "damage"].includes(type) || on !== "combat_start");

/** A consumable fires once, so its rules have no limit of their own. */
export const withoutLimits = (rules) => rules.map((rule) => without(rule, "max_fires"));

export function PassiveEditor({ passive, context: card, onChange }) {
  const context = { ...card, limited: isAction(card.kind) };
  if (!passive) {
    return html`<div class="row"><button class="ghost" onClick=${() => onChange({ name: "New passive", description: "", rules: [newRule(context)] })}>Add a passive</button></div>`;
  }
  const text = (key) => (e) => onChange({ ...passive, [key]: e.target.value });
  return html`
    <div class="fields">
      <label>Name</label>
      <span class="row">
        <input class="grow" aria-label="Passive name" value=${passive.name} onInput=${text("name")} />
        <button class="ghost" onClick=${() => onChange(null)}>Remove passive</button>
      </span>
      <label>Text</label>
      <textarea rows="2" aria-label="Passive text" placeholder="What it does, for players" value=${passive.description || ""} onInput=${text("description")}></textarea>
    </div>
    ${context.limited && html`<p class="muted small">Concerns only this ${own(context.kind)}, unless a rule or effect says otherwise under More.</p>`}
    <${RuleList} rules=${passive.rules} context=${context} atLeast=${1} onChange=${(rules) => onChange({ ...passive, rules })} />`;
}

export function RuleList({ rules, context, onChange, atLeast = 0 }) {
  const stacks = [...new Set(rules.flatMap((rule) => rule.effects.map((e) => e.stack)).filter(Boolean))];
  return html`
    ${rules.map((rule, i) => html`
      <${Rule} key=${i} number=${i + 1} rule=${rule} context=${{ ...context, stacks }}
        onChange=${(next) => onChange(rules.map((r, k) => (k === i ? next : r)))}
        onRemove=${rules.length > atLeast ? () => onChange(rules.filter((_, k) => k !== i)) : null} />`)}
    ${rules.length === 0 && html`<p class="muted">Nothing yet.</p>`}
    <div class="row"><button class="ghost" onClick=${() => onChange([...rules, newRule(context)])}>Add a rule</button></div>`;
}

/** What happens when an action card is used: effects without a rule. */
export function EffectList({ effects, context, onChange }) {
  const stacks = [...new Set(effects.map((e) => e.stack).filter(Boolean))];
  return html`
    <section class="rule" aria-label="When used">
      <div class="sentence"><b>When it is used</b></div>
      <${Effects} effects=${effects} rule=${{}} context=${{ ...context, stacks }} suffix="" onChange=${onChange} />
    </section>`;
}

function Effects({ effects, rule, context, suffix, onChange }) {
  return html`
    ${effects.map((effect, i) => html`
      <${Effect} key=${i} name=${(text) => `${text} of effect ${i + 1}${suffix}`} effect=${effect} rule=${rule} context=${context}
        onChange=${(next) => onChange(effects.map((e, k) => (k === i ? next : e)))}
        onRemove=${effects.length > 1 ? () => onChange(effects.filter((_, k) => k !== i)) : null} />`)}
    <div class="row">
      <button class="small ghost" onClick=${() => onChange([...effects, newModify(context)])}>Add an effect</button>
    </div>`;
}

// --- one rule --------------------------------------------------------------------------------

function Rule({ number, rule, context, onChange, onRemove }) {
  const { options, kind, limited } = context;
  const ownAttack = options.own_attacks.includes(rule.on);
  const onlyThisWeapon = limited && ownAttack && !rule.any_weapon;
  const set = (key, value) => onChange(put(rule, key, value));

  // Drops what can't work with the new trigger.
  const setTrigger = (on) => {
    let next = { ...rule, on };
    if (on !== "damage_taken") next = without(next, "health_below");
    if (on === "combat_start") next = without(next, "weapon_types", "fire_modes");
    if (!options.own_attacks.includes(on)) next = without(next, "any_weapon");
    else if (!ownAttack) next = { ...next, ...anyWeapon(context) };
    const effects = next.effects.filter((e) => canBe(e.type, on, options));
    next.effects = effects.length ? effects : [newModify(context)];
    onChange(next);
  };
  const name = (text) => `${text} of rule ${number}`;
  return html`
    <section class="rule" aria-label=${`Rule ${number}`}>
      <div class="with-remove"><div class="sentence">
        <b>When</b>
        <${Choice} label=${name("Trigger")} value=${rule.on} options=${withText(options.triggers, TRIGGERS)} onChange=${setTrigger} />
        ${rule.on === "damage_taken" && html`
          <span>below</span>
          <${NumberField} class="count" aria-label=${name("Health")} min="0" max="100" placeholder="any" value=${rule.health_below}
            onChange=${(value) => set("health_below", value ?? undefined)} />
          <span>% health</span>`}
        ${onlyThisWeapon && !filters(rule)
          ? html`<span>with this weapon</span>`
          : rule.on !== "combat_start" && html`
            <span>${ownAttack ? "with" : "from"}</span>
            <${WeaponFilter} label=${name("Weapons")} item=${rule} context=${context} onChange=${onChange} />`}
        </div>
        ${onRemove && html`<button class="small ghost" title=${`Remove rule ${number}`} onClick=${onRemove}>×</button>`}
      </div>
      <${Effects} effects=${rule.effects} rule=${rule} context=${context} suffix=${` of rule ${number}`}
        onChange=${(effects) => onChange({ ...rule, effects })} />
      ${(kind !== "consumable" || rule.max_fires != null) && html`
        <details open=${rule.max_fires != null || rule.any_weapon || undefined}>
          <summary>More</summary>
          <div class="sentence">
            <span>Happens at most</span>
            <${NumberField} class="count" aria-label=${name("Limit")} min="1" step="1" placeholder="any" value=${rule.max_fires}
              onChange=${(value) => set("max_fires", value ?? undefined)} />
            <span>times per fight</span>
          </div>
          ${limited && ownAttack && (kind === "weapon" || !rule.any_weapon) && html`
            <label class="check"><input type="checkbox" aria-label=${name("Any weapon")} checked=${rule.any_weapon || false}
              onChange=${(e) => onChange(e.target.checked ? { ...rule, any_weapon: true } : without(rule, "any_weapon", "weapon_types", "fire_modes"))} />
              ${" "}Also when they attack with their other weapons</label>`}
        </details>`}
    </section>`;
}

// --- one effect ------------------------------------------------------------------------------

function Effect({ effect, rule, context, name, onChange, onRemove }) {
  const { options, stacks } = context;
  const types = Object.keys(EFFECTS).filter((type) => canBe(type, rule.on, options) || effect.type === type);
  const setType = (type) => onChange(type === "reset" ? { ...newEffect.reset, stack: stacks[0] || "" } : type === "modify" ? newModify(context) : { ...newEffect[type] });
  const stackName = (label, value, change, placeholder) => html`
    <input class="stack" aria-label=${name(label)} list="rule-stacks" placeholder=${placeholder} value=${value || ""} onInput=${(e) => change(e.target.value)} />
    <datalist id="rule-stacks">${stacks.map((stack) => html`<option value=${stack} />`)}</datalist>`;
  const parts = { effect, context, name, onChange, stackName };
  return html`
    <div class="effect">
      <div class="with-remove"><div class="sentence">
        <span aria-hidden="true">→</span>
        <${Choice} label=${name("Kind")} value=${effect.type} options=${withText(types, EFFECTS)} onChange=${setType} />
        ${effect.type === "modify" && html`<${Modify} ...${parts} />`}
        ${effect.type === "reset" && html`
          ${stackName("Stack", effect.stack, (stack) => onChange({ ...effect, stack }), "name of the stacks")}
          <span>among</span>
          <${Choice} label=${name("Target")} value=${effect.target || "self"} options=${withText(options.targets, TARGETS)}
            onChange=${(target) => onChange(put(effect, "target", target === "self" ? undefined : target))} />
          <span>stacks</span>`}
        ${effect.type === "set_health" && html`
          <${NumberField} class="count" aria-label=${name("Health")} min="0" value=${effect.health} onChange=${(health) => onChange({ ...effect, health })} />`}
        ${["heal", "damage"].includes(effect.type) && html`
          <${Choice} label=${name("Target")} value=${effect.target || "self"} options=${withText(options.targets, WHO)}
            onChange=${(target) => onChange(put(effect, "target", target === "self" ? undefined : target))} />
          <span>by</span>
          <${NumberField} class="count" aria-label=${name("Amount")} min="0" value=${effect.amount} onChange=${(amount) => onChange({ ...effect, amount })} />
          <span>health</span>`}
        ${effect.type === "set_targeting" && html`
          <${Choice} label=${name("Preference")} value=${effect.prefer} options=${withText(options.preferences, PREFERENCES)}
            onChange=${(prefer) => onChange(prefer === "none" ? { ...without(effect, "strength"), prefer } : { ...effect, prefer })} />
          ${effect.prefer !== "none" && html`
            <span>, threat ×</span>
            <${NumberField} class="count" aria-label=${name("Strength")} min="1" value=${"strength" in effect ? effect.strength : 5}
              onChange=${(strength) => onChange({ ...effect, strength })} />`}
          <${Duration} ...${parts} />`}
        </div>
        ${onRemove && html`<button class="small ghost" title=${name("Remove").replace("Remove of", "Remove")} onClick=${onRemove}>×</button>`}
      </div>
      ${effect.type === "modify" && html`<${ModifyMore} ...${parts} />`}
    </div>`;
}

// "for [some seconds] [3] s"
function Duration({ effect, name, onChange }) {
  return html`
    <span>for</span>
    <${Choice} label=${name("Duration")} value=${"duration" in effect ? "seconds" : "fight"} options=${[["fight", "the whole fight"], ["seconds", "some seconds"]]}
      onChange=${(value) => onChange(put(effect, "duration", value === "seconds" ? 3 : undefined))} />
    ${"duration" in effect && html`
      <${NumberField} class="count" aria-label=${name("Seconds")} min="0" value=${effect.duration} onChange=${(duration) => onChange({ ...effect, duration })} />
      <span>s</span>`}`;
}

// Stats that belong to the fighter, not to one of their weapons.
const OF_FIGHTER = ["max_health", "threat"];

const isSet = { add: (e) => "add" in e && e.add !== 0, multiply: (e) => "multiply" in e && e.multiply !== 1 };

// "[their own] [crit chance] by [1] for [the whole fight], only with [any weapon]"
function Modify({ effect, context, name, onChange }) {
  const { options, kind, limited } = context;
  const onlyThisCard = limited && !effect.any_weapon;
  const [chosen, setChosen] = useState("add"); // counts while neither changes anything yet
  const both = chosen === "both" || (isSet.add(effect) && isSet.multiply(effect));
  const mode = both ? "both" : isSet.multiply(effect) ? "multiply" : isSet.add(effect) ? "add" : chosen;
  const setMode = (next) => {
    setChosen(next);
    const values = without(effect, "add", "multiply");
    if (next !== "multiply") values.add = isSet.add(effect) ? effect.add : 1;
    if (next !== "add") values.multiply = isSet.multiply(effect) ? effect.multiply : 1.1;
    onChange(values);
  };
  const counts = (stat) => (kind === "weapon" ? !OF_FIGHTER.includes(stat) : options.of_any_action.includes(stat));
  const stats = options.stats.filter((stat) => !onlyThisCard || counts(stat) || effect.stat === stat);
  const set = (key) => (value) => onChange({ ...effect, [key]: value });
  // Threat has nothing to do with weapons, so a filter can't work.
  const setStat = (stat) => onChange({ ...(stat === "threat" ? without(effect, "weapon_types", "fire_modes") : effect), stat });
  return html`
    ${onlyThisCard && (effect.target || "self") === "self"
      ? html`<span>for this ${own(kind)} the</span>`
      : html`<${Choice} label=${name("Target")} value=${effect.target || "self"} options=${withText(options.targets, TARGETS)}
          onChange=${(target) => onChange(put(effect, "target", target === "self" ? undefined : target))} />`}
    <${Choice} label=${name("Stat")} value=${effect.stat} options=${withText(stats, STATS)} onChange=${setStat} />
    <${Choice} label=${name("How")} value=${mode} options=${[["add", "by adding"], ["multiply", "by multiplying with"], ["both", "by adding and multiplying"]]} onChange=${setMode} />
    ${mode !== "multiply" && html`<${NumberField} class="count" aria-label=${name("Add")} value=${"add" in effect ? effect.add : 0} onChange=${set("add")} />`}
    ${mode === "both" && html`<span>, then ×</span>`}
    ${mode !== "add" && html`<${NumberField} class="count" aria-label=${name("Multiply")} min="0" value=${"multiply" in effect ? effect.multiply : 1} onChange=${set("multiply")} />`}
    <${Duration} effect=${effect} name=${name} onChange=${onChange} />
    ${(effect.stat === "threat" ? filters(effect) : !onlyThisCard || filters(effect)) && html`
      <span>when using</span>
      <${WeaponFilter} label=${name("Weapons")} item=${effect} context=${context} onChange=${onChange} />`}`;
}

function ModifyMore({ effect, context, name, onChange, stackName }) {
  const { kind, limited, options } = context;
  // Without any_weapon, an action card's passive changes only that card.
  const setAny = (on) => {
    if (on) { onChange({ ...effect, any_weapon: true }); return; }
    const next = without(effect, "any_weapon", "target", "weapon_types", "fire_modes");
    if (kind === "action") onChange(options.of_any_action.includes(next.stat) ? next : { ...next, stat: "cycle_time" });
    else onChange(OF_FIGHTER.includes(next.stat) ? { ...next, stat: "damage" } : next);
  };
  const setStack = (stack) => onChange(stack ? { ...effect, stack } : without(effect, "stack", "max_stacks"));
  return html`
    <details open=${effect.stack !== undefined || effect.any_weapon || undefined}>
      <summary>More</summary>
      <div class="sentence">
        <span>Stacks named</span>
        ${stackName("Stack", effect.stack, setStack, "doesn't stack by name")}
        ${effect.stack && html`
          <span>, at most</span>
          <${NumberField} class="count" aria-label=${name("Most stacks")} min="1" step="1" value=${"max_stacks" in effect ? effect.max_stacks : 1}
            onChange=${(max_stacks) => onChange({ ...effect, max_stacks })} />
          <span>at once</span>`}
      </div>
      ${limited && html`
        <label class="check"><input type="checkbox" aria-label=${name("Any weapon")} checked=${effect.any_weapon || false}
          onChange=${(e) => setAny(e.target.checked)} /> Counts for the whole fighter, not just this ${own(kind)} (needed for max health, threat and other fighters)</label>`}
    </details>`;
}

// "any weapon", or those of certain types.
function WeaponFilter({ label, item, context, onChange }) {
  const [chosen, setChosen] = useState(false); // "certain weapons", but none ticked yet
  const some = chosen || filters(item);
  const toggle = (key, type, on) => {
    const next = on ? [...(item[key] || []), type] : item[key].filter((t) => t !== type);
    setChosen(true);
    onChange(put(item, key, next.length ? next : undefined));
  };
  const boxes = (key) => [...new Set([...context[key], ...(item[key] || [])])].map((type) => html`
    <label class="check" key=${type}><input type="checkbox" aria-label=${`${label}: ${type}`} checked=${(item[key] || []).includes(type)}
      onChange=${(e) => toggle(key, type, e.target.checked)} /> ${type}</label>`);
  return html`
    <${Choice} label=${label} value=${some ? "some" : "any"} options=${[["any", "any weapon"], ["some", "certain weapons"]]}
      onChange=${(value) => { setChosen(value === "some"); if (value === "any") onChange(without(item, "weapon_types", "fire_modes")); }} />
    ${some && html`<span class="weapon-filter"><span class="checks">${boxes("weapon_types")}</span><span class="checks">${boxes("fire_modes")}</span></span>`}`;
}
