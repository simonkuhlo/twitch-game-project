// The live cue "cards.boss_fight": a boss fight from the sign-up to its result.
// Copy it to assets/cards/cues/boss_fight.js in the project folder to change it.
//
// The state and the events are described in features/cards/README.md, "cards.boss_fight".
// Events change what is shown at the moment they happened; the state that came with them
// follows right after, so nothing is wrong for long, whatever an event left out.

import { html, render } from "/static/common/kit.js";

const DEAD_STAYS_S = 1.5; // then a living fighter gets the place among the detailed ones
const SHOT_MS = 140;
const NUMBER_MS = 1000;
const USED_MS = 1200;
const ONE_NUMBER_MS = 300; // damage within this time is added up, or nobody could read it
const TOO_LATE_S = 1; // e.g. while OBS didn't show the page: no effects for what is long over
const FADE_MS = 500;
const MANY = 40; // compact fighters, from which on they get smaller

const STYLE = `
.boss-fight {
  /* Sizes are for a 1920x1080 overlay, 1em = 16px there, and scale to the real size. */
  font-size: min(0.8333vw, 1.4815vh);
  position: relative;
  display: grid;
  grid-template-columns: 20em 1fr;
  gap: 0 1.5em;
  width: 100em;
  padding: 1.25em 1.5em;
  animation: tg-pop-in 400ms var(--tg-ease-pop) both;
}
.boss-fight.leaves { animation: tg-fade-out ${FADE_MS}ms forwards; }
.boss-fight header {
  grid-column: 1 / -1;
  display: grid; grid-template-columns: 1fr auto 1fr; align-items: center;
  min-height: 3em;
  margin-bottom: 0.5em;
}
.boss-fight h1 { grid-column: 2; margin: 0; font-size: 1.9em; line-height: 1.2; text-align: center; }
.boss-fight .over h1 { color: var(--tg-gold); font-size: 2.4em; }
.boss-fight .count { font-size: 1.25em; color: var(--tg-muted); }
.boss-fight .timer {
  grid-column: 3; justify-self: end; font-size: 1.9em; font-weight: bold;
  font-variant-numeric: tabular-nums lining-nums;
}
.boss-fight .timer.paused { color: var(--tg-muted); }
.boss-fight .name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.boss-fight .bar {
  position: relative; height: 0.9em; overflow: hidden;
  border-radius: 0.45em; background: var(--tg-track);
}
.boss-fight .bar > div {
  height: 100%; background: var(--tg-success); transition: width 150ms ease-out;
}
.boss-fight .low > div { background: var(--tg-error); }

.boss-fight .boss { text-align: center; }
.boss-fight .boss img { width: 11em; height: 11em; }
.boss-fight .boss .name { font-size: 1.6em; font-weight: bold; }
.boss-fight .boss .bar { height: 1.5em; margin: 0.4em 0; border-radius: 0.75em; }
.boss-fight .boss .health { font-size: 1.25em; font-variant-numeric: tabular-nums lining-nums; }

.boss-fight .detailed { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 0.6em; }
.boss-fight .detailed .fighter {
  display: grid; grid-template-columns: 3.75em minmax(0, 1fr); align-items: center; gap: 0 0.5em;
  padding: 0.4em; border-radius: var(--tg-radius); background: var(--tg-panel-2);
}
.boss-fight .detailed img { grid-row: 1 / 4; width: 3.75em; height: 3.75em; }
.boss-fight .detailed .name { font-size: 1.05em; font-weight: bold; }
.boss-fight .detailed .health { font-size: 1em; color: var(--tg-muted); }

.boss-fight .allies { margin-bottom: 0.6em; }
.boss-fight .allies .fighter { outline: 0.15em solid var(--tg-accent); outline-offset: -0.15em; }
.boss-fight .allies .label { color: var(--tg-accent); font-weight: bold; }

.boss-fight .compact {
  display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: 0.4em 0.6em;
  margin-top: 0.75em;
}
.boss-fight .compact.many { grid-template-columns: repeat(12, minmax(0, 1fr)); }
.boss-fight .compact .fighter { padding: 0.1em 0.25em 0.25em; }
.boss-fight .compact .bar { height: 0.4em; }

.boss-fight img { object-fit: contain; display: block; margin: 0 auto; background: var(--tg-image-bg); }
.boss-fight .dead { opacity: 0.45; filter: grayscale(1); }
.boss-fight .dead .name { text-decoration: line-through; }

.boss-fight .effects { position: absolute; inset: 0; pointer-events: none; }
.boss-fight .effects > * { position: absolute; left: 0; top: 0; }
.boss-fight .shot { width: 1.6em; height: 0.3em; border-radius: 0.15em; background: var(--tg-gold); }
.boss-fight .shot.crit { background: var(--tg-error); height: 0.45em; }
.boss-fight .shot.miss, .boss-fight .shot.blocked { background: var(--tg-muted); }
.boss-fight .number {
  font-size: 1.5em; font-weight: bold; color: var(--tg-error);
  text-shadow: 0 0 0.2em var(--tg-panel), 0 0 0.2em var(--tg-panel);
  font-variant-numeric: tabular-nums lining-nums;
}
.boss-fight .number.boss { font-size: 2.4em; }
.boss-fight .number.heal { color: var(--tg-success); }
.boss-fight .used {
  padding: 0.1em 0.5em; border-radius: var(--tg-radius); background: var(--tg-panel);
  color: var(--tg-accent); font-size: 1.1em; font-weight: bold; white-space: nowrap;
}
`;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const isDead = (fighter) => fighter.alive === false;

const clockText = (seconds) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

// Before the fight nobody has a health yet: a full bar, and an empty line for the number.
const Bar = ({ fighter }) => {
  const part = fighter.max_health ? Math.min(fighter.health / fighter.max_health, 1) : 1;
  return html`<div class=${part < 0.3 ? "bar low" : "bar"}>
    <div style=${{ width: `${100 * part}%` }}></div>
  </div>`;
};

const Health = ({ fighter }) =>
  html`<div class="health">${
    fighter.max_health
      ? `${Math.ceil(fighter.health)} / ${Math.ceil(fighter.max_health)}`
      : "\u00a0"
  }</div>`;

// `label`: only for allies, before their name.
const Fighter = ({ id, fighter, assets, detailed, label }) => html`
  <div class=${isDead(fighter) ? "fighter dead" : "fighter"} data-fighter=${id}>
    ${detailed && html`<img src=${`${assets}/${fighter.image}`} alt="" />`}
    <div class="name">${label && html`<span class="label">${label}</span> `}${fighter.name}</div>
    <${Bar} fighter=${fighter} />
    ${detailed && html`<${Health} fighter=${fighter} />`}
  </div>`;

const Fight = ({ state, seconds, detailed, compact, assets }) => {
  const list = (ids, big) =>
    ids.map((id) => html`<${Fighter}
      key=${id} id=${id} fighter=${state.fighters[id]} assets=${assets} detailed=${big} />`);
  const allies = Object.entries(state.allies ?? {});
  return html`
    <header class=${state.phase}>
      <div class="count">${state.count}</div>
      <h1>${state.headline}</h1>
      ${seconds !== null && html`<div class=${state.paused ? "timer paused" : "timer"}>${clockText(seconds)}</div>`}
    </header>
    <div class=${isDead(state.boss) ? "boss dead" : "boss"} data-fighter="boss">
      <img src=${`${assets}/${state.boss.image}`} alt="" />
      <div class="name">${state.boss.name}</div>
      <${Bar} fighter=${state.boss} />
      <${Health} fighter=${state.boss} />
    </div>
    <div>
      ${allies.length > 0 && html`<div class="detailed allies">
        ${allies.map(([id, ally]) => html`<${Fighter}
          key=${id} id=${id} fighter=${ally} assets=${assets} detailed label=${state.ally_label} />`)}
      </div>`}
      <div class="detailed joined">${list(detailed, true)}</div>
      <div class=${compact.length > MANY ? "compact many" : "compact"}>${list(compact, false)}</div>
    </div>`;
};

// Who is shown in detail: the first ones who joined, and later living ones for those who died.
class Places {
  #ids = [];
  #diedAt = new Map();

  arrange(fighters, amount, time) {
    for (const [id, fighter] of Object.entries(fighters)) {
      if (!isDead(fighter)) this.#diedAt.delete(id);
      else if (!this.#diedAt.has(id)) this.#diedAt.set(id, time);
    }
    this.#ids = this.#ids.filter((id) => id in fighters);
    const others = Object.keys(fighters).filter((id) => !this.#ids.includes(id));
    const living = others.filter((id) => !isDead(fighters[id]));
    const dead = others.filter((id) => isDead(fighters[id]));
    while (this.#ids.length < amount && living.length + dead.length > 0) {
      this.#ids.push(living.shift() ?? dead.shift());
    }
    this.#ids = this.#ids.map((id) => {
      const free = isDead(fighters[id]) && time - this.#diedAt.get(id) >= DEAD_STAYS_S;
      if (!free || living.length === 0) return id;
      dead.push(id);
      return living.shift();
    });
    return { detailed: this.#ids, compact: [...living, ...dead] };
  }
}

// Shots and numbers: short-lived elements on top of the rest.
class Effects {
  #box;
  #layer;
  #numbers = new Map(); // fighter → the last number over them, while more is added to it

  constructor(box, layer) {
    this.#box = box;
    this.#layer = layer;
  }

  shot(from, to, outcome) {
    const start = this.#middle(from);
    const end = this.#middle(to);
    if (!start || !end) return;
    const angle = Math.atan2(end.y - start.y, end.x - start.x);
    const at = ({ x, y }) =>
      `translate(${x}px, ${y}px) translate(-50%, -50%) rotate(${angle}rad)`;
    const shot = this.#add(`shot ${outcome}`);
    const flight = [{ transform: at(start) }, { transform: at(end) }];
    this.#play(shot, flight, { duration: SHOT_MS });
  }

  number(id, amount, kind) {
    const now = performance.now();
    const last = this.#numbers.get(`${kind} ${id}`);
    if (last && now - last.since < ONE_NUMBER_MS) {
      last.amount += amount;
      last.write();
      return;
    }
    const place = this.#middle(id);
    if (!place || place.compact) return; // too small for numbers; their bar shows it
    const element = this.#add(`number ${kind} ${id === "boss" ? "boss" : ""}`);
    const entry = { since: now, amount, write: () => {
      element.textContent = `${kind === "heal" ? "+" : "-"}${Math.round(entry.amount)}`;
    } };
    entry.write();
    this.#numbers.set(`${kind} ${id}`, entry);
    const x = place.x + (Math.random() - 0.5) * place.width * 0.4;
    const at = (up) => `translate(${x}px, ${place.y}px) translate(-50%, ${-50 - up}%)`;
    this.#play(
      element,
      [
        { transform: at(0), opacity: 1 },
        { transform: at(80), opacity: 1, offset: 0.7 },
        { transform: at(110), opacity: 0 },
      ],
      { duration: NUMBER_MS, easing: "ease-out" },
    );
  }

  // The name of the action card a fighter uses, on the edge of their box: above the boss, below
  // the others, where it covers neither name nor health.
  used(id, name) {
    const place = this.#middle(id);
    if (!place || place.compact) return;
    const element = this.#add("used");
    element.textContent = name;
    const at = `translate(${place.x}px, ${place.y + (id === "boss" ? -place.height : place.height) / 2}px) translate(-50%, -50%)`;
    const frames = [
      { transform: `${at} scale(0.6)`, opacity: 0 },
      { transform: at, opacity: 1, offset: 0.15 },
      { transform: at, opacity: 1, offset: 0.8 },
      { transform: at, opacity: 0 },
    ];
    this.#play(element, frames, { duration: USED_MS });
  }

  #add(className) {
    const element = document.createElement("div");
    element.className = className;
    this.#layer.append(element);
    return element;
  }

  #play(element, frames, options) {
    element.animate(frames, { ...options, fill: "both" }).finished.finally(() => element.remove());
  }

  #middle(id) {
    const element = this.#box.querySelector(`[data-fighter="${CSS.escape(id)}"]`);
    if (!element) return null;
    const box = this.#box.getBoundingClientRect();
    const { left, top, width, height } = element.getBoundingClientRect();
    return {
      x: left - box.left - this.#box.clientLeft + width / 2,
      y: top - box.top - this.#box.clientTop + height / 2,
      width,
      height,
      compact: element.parentElement.classList.contains("compact"),
    };
  }
}

export function start({ element, state: first, assets, clock }) {
  const style = document.createElement("style");
  style.textContent = STYLE;
  const box = document.createElement("div");
  box.className = "tg-panel boss-fight";
  const content = document.createElement("div");
  content.style.display = "contents";
  const layer = document.createElement("div");
  layer.className = "effects";
  box.append(content, layer);
  element.append(style, box);

  const places = new Places();
  const effects = new Effects(box, layer);
  let state; // what is shown: changed by events, replaced by every new state
  let seconds = null;
  let over = false;
  let drawing = false;

  const timeLeft = () =>
    state.until === undefined ? null : Math.max(Math.ceil(state.until - clock.time), 0);

  const draw = () => {
    drawing = false;
    seconds = timeLeft();
    const { detailed, compact } = places.arrange(
      state.fighters, state.detailed_fighters, clock.time,
    );
    render(html`<${Fight} ...${{ state, seconds, detailed, compact, assets }} />`, content);
  };
  // However much happens at the same moment, it is drawn once.
  const drawSoon = () => {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(draw);
  };
  const show = (next) => {
    state = structuredClone(next);
    drawSoon();
  };

  const happen = (event) => {
    const fighter = event.fighter === "boss"
      ? state.boss : state.fighters[event.fighter] ?? state.allies?.[event.fighter];
    if (!fighter) return; // they have just joined: the state follows
    if (event.health !== undefined && fighter.max_health) fighter.health = event.health;
    if (event.type === "died") {
      fighter.alive = false;
      clock.at(event.t + DEAD_STAYS_S, drawSoon);
    }
    drawSoon();
    if (clock.time - event.t > TOO_LATE_S) return;
    if (event.type === "attack") effects.shot(event.by, event.fighter, event.outcome);
    if (event.type === "action") effects.used(event.fighter, event.name);
    if (event.amount > 0) {
      effects.number(event.fighter, event.amount, event.type === "heal" ? "heal" : "damage");
    }
  };

  state = structuredClone(first);
  draw();
  clock.watch(() => {
    if (!over && timeLeft() !== seconds) drawSoon();
  });

  return {
    update(next, events) {
      for (const event of events) clock.at(event.t, () => over || happen(event));
      clock.at(next.time, () => over || show(next));
    },
    async end(last) {
      over = true;
      show(last);
      await sleep(Math.max(last.outro_ms - FADE_MS, 0));
      box.classList.add("leaves");
      await sleep(FADE_MS);
    },
  };
}
