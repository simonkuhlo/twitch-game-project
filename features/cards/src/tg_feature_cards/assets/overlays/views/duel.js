// Two sides face each other: portraits, health, when everybody acts next and what their cards do.
// Made for duels, but shows every fight. What it looks like is chosen with the settings the fight
// brings along (`look`, see features/cards/docs/combat-overlay.md#duel): base.css is always there,
// and each option has a style file per choice in duel/. The combat lab shows them all.

import { html, render } from "/static/common/kit.js";
import { fadeOut, fitScreen, preload } from "/static/common/overlay.js";

// The options with a style file per choice, in the order the files are put together: a later one
// may change what an earlier one says.
const STYLED = ["layout", "activation", "action_rate", "weapon_progress", "shots", "melee", "intro", "result"];

// For fights that bring no look, e.g. a boss fight.
const STANDARD = {
  layout: "compact", corner: "bottom-right", scale: 1, gap: 1, activation: "mixed", card_ms: 800,
  action_rate: "around", weapon_progress: "ring", shots: "tracer", melee: "slash",
  intro: "entrance", result: "spotlight",
};

const LONG_AGO_MS = -600_000;
const SPREAD = [-1, 0, 1]; // where the numbers over a fighter are, in turn

const styles = new Map(); // address → what is in it: loaded once per page

async function styleOf(address) {
  if (!styles.has(address)) {
    const response = await fetch(address, { cache: "no-store" });
    if (!response.ok) throw new Error(`Style ${address}: ${response.status}`);
    styles.set(address, await response.text());
  }
  return styles.get(address);
}

const Progress = ({ progress, state, radius }) => html`
  <span class="duel-progress" data-state=${state} data-pace=${progress.pace} data-busy=${String(progress.busy)}
    data-since=${progress.since} data-until=${progress.until}>
    <svg viewBox="0 0 100 100"><circle cx="50" cy="50" r=${radius} pathLength="100" /></svg><i></i>
  </span>`;

// What scripts put into the page themselves (see Happenings) has an element of its own, so it
// doesn't get in the way of what is drawn here.
const Place = ({ name, of, box = false }) =>
  html`<span class=${`duel-${name}`} data-place=${`${name} ${of}`} style=${box ? "" : "display: contents"}></span>`;

const Tile = ({ id, card, assets }) => html`
  <div class="duel-tile" data-kind=${card.kind}>
    <img src=${`${assets}/${card.image}`} alt="" />
    ${card.cycling && html`<${Progress} key=${`c${card.cycling.since}`} progress=${card.cycling} state="cycling" radius="45.5" />`}
    ${card.reloading && html`<${Progress} key=${`r${card.reloading.since}`} progress=${card.reloading} state="reloading" radius="45.5" />`}
    ${(card.used_up || card.burned) && html`<i key="gone" class="duel-burned"></i>`}
    <${Place} key="uses" name="uses" of=${id} />
  </div>`;

const Fighter = ({ id, fighter, offset, won, died, assets }) => {
  const cards = Object.entries(fighter.cards ?? {});
  const tiles = (place) => cards
    .filter(([, card]) => card.place === place)
    .map(([key, card]) => html`<${Tile} key=${key} id=${`${id} ${key}`} card=${card} assets=${assets} />`);
  const part = fighter.max_health ? Math.min(fighter.health / fighter.max_health, 1) : 1;
  return html`
    <section class="duel-fighter" data-side=${sideOf(fighter)} data-won=${won} style=${`--offset: ${offset}`}>
      <div class="duel-portrait" data-died=${died !== undefined} style=${`--died: ${died ?? 0}ms`}>
        <div class="duel-action">
          ${fighter.acts && html`<${Progress} key=${fighter.acts.since} progress=${fighter.acts} radius="25" />`}
          <${Place} key="blinks" name="blinks" of=${id} />
        </div>
        <img src=${`${assets}/${fighter.image}`} alt="" />
        <${Place} name="effects" of=${id} />
      </div>
      <div class="duel-info">
        <div class="duel-name">${fighter.label && `${fighter.label} `}${fighter.name}</div>
        <div class="duel-health"><i style=${`width: ${100 * part}%`}></i></div>
        <div class="duel-action-cards">${tiles("action")}</div>
        <div class="duel-passives">${tiles("passive")}</div>
      </div>
      <${Place} name="flashes" of=${id} box />
      <${Place} name="numbers" of=${id} box />
    </section>`;
};

const sideOf = (fighter) => (fighter.side === 0 ? 0 : 1);

// Where everybody stands in their side's column, counted from its middle: 0 alone, -0.5 and 0.5
// for two.
function arrange(fighters) {
  const sides = [[], []];
  for (const [id, fighter] of Object.entries(fighters)) sides[sideOf(fighter)].push(id);
  const offsets = Object.fromEntries(
    sides.flatMap((ids) => ids.map((id, i) => [id, i - (ids.length - 1) / 2])),
  );
  return { offsets, rows: Math.max(...sides.map((ids) => ids.length), 1) };
}

// Everything that is there for a moment only. It is put into the page as soon as it is known, a
// little before its time, so an attacker can take a swing before the hit.
class Happenings {
  #box;
  #assets;
  #clock;
  #cardMs;
  #lanes = new Map(); // fighter → until when each place for a flashing card is taken
  #numbers = new Map(); // fighter → how many numbers there were

  constructor(box, assets, clock, cardMs) {
    this.#box = box;
    this.#assets = assets;
    this.#clock = clock;
    this.#cardMs = cardMs;
  }

  show(event, fight, offsets) {
    const { fighter: id, type, t } = event;
    if (type === "attack") {
      this.#attack(event, fight, offsets);
      this.#use(event.by, event.card, t, fight);
      if (event.outcome === "blocked") this.#add("effects", id, "i", t, "duel-effect", { effect: "blocked" });
    }
    if (type === "action") this.#use(id, event.card, t, fight);
    if (type === "idle") this.#blink(id, "idle", t);
    if (type === "saved") this.#add("effects", id, "i", t, "duel-effect", { effect: "saved" });
    if (type === "rule") {
      this.#glow(id, event.card, t);
      this.#flash(id, fight.fighters[id]?.cards?.[event.card], event.name, this.#freeLane(id, t), t);
    }
    if (event.amount > 0) this.#number(id, event);
  }

  #use(id, key, t, fight) {
    this.#blink(id, "use", t);
    this.#glow(id, key, t);
    const card = fight.fighters[id]?.cards?.[key];
    this.#flash(id, card, card?.name, 0, t);
  }

  #blink(id, action, t) {
    this.#add("blinks", id, "i", t, "duel-blink", { action });
  }

  #glow(id, key, t) {
    this.#add("uses", `${id} ${key}`, "i", t, "duel-used");
  }

  #flash(id, card, label, lane, t) {
    if (!card) return;
    const element = this.#add("flashes", id, "div", t, "duel-flash", { kind: card.kind, lane });
    if (!element) return;
    element.style.setProperty("--lane", lane);
    element.style.setProperty("--color", card.color);
    const text = document.createElement("span");
    text.textContent = label;
    element.append(this.#image(card.image), text);
  }

  #freeLane(id, t) {
    const lanes = this.#lanes.get(id) ?? [];
    this.#lanes.set(id, lanes);
    let lane = lanes.findIndex((until) => until <= t);
    if (lane < 0) lane = lanes.length;
    lanes[lane] = t + this.#cardMs / 1000;
    return lane + 1; // 0 is the action cards' place
  }

  #number(id, { t, type, amount, text, outcome }) {
    const heal = type === "heal";
    const element = this.#add("numbers", id, "b", t, "", { heal, crit: outcome === "crit" });
    if (!element) return;
    const count = this.#numbers.get(id) ?? 0;
    this.#numbers.set(id, count + 1);
    element.style.setProperty("--spread", SPREAD[count % SPREAD.length]);
    element.textContent = text ?? `${heal ? "+" : "-"}${Math.round(amount)}`;
  }

  #attack({ by, fighter, card, outcome, t }, fight, offsets) {
    const attacker = fight.fighters[by];
    if (!attacker || !(fighter in offsets)) return; // somebody who has just joined
    const weapon = attacker.cards?.[card];
    const data = { side: sideOf(attacker), type: weapon?.weapon_type ?? "", outcome };
    const element = this.#add("attacks", "", "div", t, "duel-attack", data);
    element.style.setProperty("--offset", offsets[by]);
    element.style.setProperty("--target", offsets[fighter]);
    const parts = ["smoke", "line", "muzzle", "slash", "impact"].map((part) => {
      const piece = document.createElement("b");
      piece.className = `duel-${part}`;
      return piece;
    });
    element.append(
      this.#image(attacker.image, "duel-lunge"),
      ...(weapon ? [this.#image(weapon.image, "duel-swing")] : []),
      ...parts,
    );
  }

  #image(path, name = "") {
    const image = new Image();
    image.className = name;
    image.alt = "";
    image.src = `${this.#assets}/${path}`;
    return image;
  }

  // An element that is animated by its style, at time `t`, and then removed.
  #add(place, of, tag, t, name, data = {}) {
    const parent = this.#box.querySelector(`[data-place="${CSS.escape(`${place} ${of}`)}"]`);
    if (!parent) return null;
    const element = document.createElement(tag);
    element.className = name;
    Object.assign(element.dataset, data);
    element.style.setProperty("--at", `${Math.round((t - this.#clock.time) * 1000)}ms`);
    parent.append(element);
    // Not now: whoever called this isn't done with it.
    requestAnimationFrame(async () => {
      const animations = element.getAnimations({ subtree: true });
      await Promise.all(animations.map((animation) => animation.finished.catch(() => {})));
      element.remove();
    });
    return element;
  }
}

export async function start({ element, fight: first, assets, clock }) {
  const look = { ...STANDARD, ...first.look };
  const names = ["base", ...STYLED.map((option) => `${option}-${look[option]}`)];
  const style = document.createElement("style");
  const images = Object.values(first.fighters).flatMap((fighter) =>
    [fighter, ...Object.values(fighter.cards ?? {})].map(({ image }) => `${assets}/${image}`));
  const [texts] = await Promise.all([
    Promise.all(names.map((name) => styleOf(`${assets}/overlays/views/duel/${name}.css`))),
    preload(images),
  ]);
  style.textContent = texts.join("\n");

  let fight = first;
  let layout = arrange(fight.fighters);
  let drawing = false;
  const died = new Map(); // fighter → when, in ms from when it became known

  const fromNow = (time) => Math.round((time - clock.time) * 1000);
  const box = document.createElement("div");
  box.className = "duel";
  Object.assign(box.dataset, { layout: look.layout, corner: look.corner, activation: look.activation });
  const starting = first.phase === "start";
  const timing = {
    "--scale": look.scale,
    "--gap": look.gap,
    "--card": `${look.card_ms}ms`,
    "--begin": `${starting ? fromNow(first.since) : LONG_AGO_MS}ms`,
    "--intro": `${starting ? Math.round((first.until - first.since) * 1000) : 0}ms`,
  };
  for (const [name, value] of Object.entries(timing)) box.style.setProperty(name, value);

  const draw = () => {
    drawing = false;
    layout = arrange(fight.fighters);
    box.style.setProperty("--rows", layout.rows);
    const over = fight.phase === "over";
    if (over && !box.style.getPropertyValue("--end")) {
      box.style.setProperty("--end", `${fight.since === undefined ? 0 : fromNow(fight.since)}ms`);
    }
    for (const [id, fighter] of Object.entries(fight.fighters)) {
      if (fighter.alive === false && !died.has(id)) died.set(id, LONG_AGO_MS);
    }
    render(html`
      <div class="duel-scene">
        <div class="duel-backdrop tg-panel"></div>
        ${Object.entries(fight.fighters).map(([id, fighter]) => html`
          <${Fighter} key=${id} id=${id} fighter=${fighter} offset=${layout.offsets[id]}
            won=${over ? String(fighter.side === fight.winner) : undefined} died=${died.get(id)} assets=${assets} />`)}
        <${Place} name="attacks" of="" />
        <div class="duel-versus">VS</div>
        ${over && fight.headline && html`<div class="duel-result">${fight.headline}</div>`}
      </div>`, box);
    fill();
  };
  // However much happens at the same moment, it is drawn once.
  const drawSoon = () => {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(draw);
  };

  // How far everything is that gets ready.
  const fill = () => {
    const now = clock.time;
    for (const progress of box.querySelectorAll('.duel-progress[data-busy="false"]')) {
      const { since, until } = progress.dataset;
      const done = Math.min(Math.max((now - since) / (until - since), 0), 1);
      progress.style.setProperty("--done", done.toFixed(4));
    }
  };

  element.append(style);
  fitScreen(element).append(box);
  draw();
  const stopWatching = clock.watch(fill);
  const happenings = new Happenings(box, assets, clock, look.card_ms);

  return {
    expect(event, now) {
      if (event.type === "died") {
        died.set(event.fighter, fromNow(event.t));
        drawSoon();
      } else happenings.show(event, now, layout.offsets);
    },
    show(next) {
      fight = next;
      drawSoon();
    },
    happen(event, now) {
      fight = now;
      drawSoon();
    },
    async leave() {
      stopWatching();
      await fadeOut(box, fight.fade_ms);
    },
  };
}
