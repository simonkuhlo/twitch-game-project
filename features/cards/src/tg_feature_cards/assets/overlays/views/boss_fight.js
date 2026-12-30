// A boss fight from the sign-up to its result: the boss on the left, everybody else on the right.
// Copy it to assets/cards/overlays/views/ in the project folder to change it. What it gets is
// described in features/cards/docs/combat-overlay.md.

import { html, render } from "/static/common/kit.js";
import { Effects, fadeOut, fitScreen } from "/static/common/overlay.js";

const DEAD_STAYS_S = 1.5; // then a living fighter gets the place among the detailed ones
const SHOT_MS = 140;
const NUMBER_MS = 1000;
const USED_MS = 1200;
const ONE_NUMBER_MS = 300; // damage within this time is added up, or nobody could read it
const MANY = 40; // compact fighters, from which on they get smaller

const STYLE = `
.boss-fight {
  font-size: 16px; /* of the 1920x1080 screen it is on */
  position: absolute; left: 50%; bottom: 48px; margin-left: -50em;
  display: grid;
  grid-template-columns: 20em 1fr;
  gap: 0 1.5em;
  width: 100em;
  padding: 1.25em 1.5em;
  animation: tg-pop-in 400ms var(--tg-ease-pop) both;
}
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
.boss-fight .shot { width: 1.6em; height: 0.3em; border-radius: 0.15em; background: var(--tg-gold); }
.boss-fight .shot.crit { background: var(--tg-error); height: 0.45em; }
.boss-fight .shot.miss, .boss-fight .shot.blocked { background: var(--tg-muted); }
.boss-fight .number {
  font-size: 1.5em; font-weight: bold; color: var(--tg-error);
  text-shadow: 0 0 0.2em var(--tg-panel), 0 0 0.2em var(--tg-panel);
  font-variant-numeric: tabular-nums lining-nums;
}
.boss-fight .number.on-boss { font-size: 2.4em; }
.boss-fight .number.heal { color: var(--tg-success); }
.boss-fight .used {
  padding: 0.1em 0.5em; border-radius: var(--tg-radius); background: var(--tg-panel);
  color: var(--tg-accent); font-size: 1.1em; font-weight: bold; white-space: nowrap;
}
`;

const isDead = (fighter) => fighter.alive === false;

const withRole = (fight, role) =>
  Object.fromEntries(Object.entries(fight.fighters).filter(([, f]) => f.role === role));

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

const Fighter = ({ id, fighter, assets, detailed }) => html`
  <div class=${isDead(fighter) ? "fighter dead" : "fighter"} data-fighter=${id}>
    ${detailed && html`<img src=${`${assets}/${fighter.image}`} alt="" />`}
    <div class="name">${fighter.label && html`<span class="label">${fighter.label}</span> `}${fighter.name}</div>
    <${Bar} fighter=${fighter} />
    ${detailed && html`<${Health} fighter=${fighter} />`}
  </div>`;

const Fight = ({ fight, seconds, detailed, compact, assets }) => {
  const list = (ids, big) =>
    ids.map((id) => html`<${Fighter}
      key=${id} id=${id} fighter=${fight.fighters[id]} assets=${assets} detailed=${big} />`);
  const allies = Object.keys(withRole(fight, "ally"));
  const [bossId, boss] = Object.entries(withRole(fight, "boss"))[0] ?? [];
  return html`
    <header class=${fight.phase}>
      <div class="count">${fight.count}</div>
      <h1>${fight.headline}</h1>
      ${seconds !== null && html`<div class=${fight.paused ? "timer paused" : "timer"}>${clockText(seconds)}</div>`}
    </header>
    ${boss && html`<div class=${isDead(boss) ? "boss dead" : "boss"} data-fighter=${bossId}>
      <img src=${`${assets}/${boss.image}`} alt="" />
      <div class="name">${boss.name}</div>
      <${Bar} fighter=${boss} />
      <${Health} fighter=${boss} />
    </div>`}
    <div>
      ${allies.length > 0 && html`<div class="detailed allies">
        ${list(allies, true)}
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

// Shots, numbers and names over the fighters.
class FightEffects {
  #box;
  #effects;
  #numbers = new Map(); // fighter → the last number over them, while more is added to it

  constructor(box, layer, clock) {
    this.#box = box;
    this.#effects = new Effects(layer, { clock });
  }

  show(event, fighter) {
    const at = event.t;
    const isBoss = fighter.role === "boss";
    if (event.type === "attack") {
      const [from, to] = [this.#place(event.by), this.#place(event.fighter)];
      if (from && to) this.#effects.fly(`shot ${event.outcome}`, from, to, { at, duration: SHOT_MS });
    }
    if (event.type === "action") this.#used(event.fighter, event.name, isBoss, at);
    if (event.amount > 0) {
      const kind = event.type === "heal" ? "heal" : "damage";
      this.#number(event.fighter, event.amount, kind, isBoss, at);
    }
  }

  #number(id, amount, kind, isBoss, at) {
    const now = performance.now();
    const last = this.#numbers.get(`${kind} ${id}`);
    const text = (sum) => `${kind === "heal" ? "+" : "-"}${Math.round(sum)}`;
    if (last && now - last.since < ONE_NUMBER_MS) {
      last.amount += amount;
      last.element.textContent = text(last.amount);
      return;
    }
    const place = this.#place(id);
    if (!place || place.compact) return; // too small for numbers; their bar shows it
    const x = place.x + (Math.random() - 0.5) * place.width * 0.4;
    const element = this.#effects.float(
      isBoss ? `number ${kind} on-boss` : `number ${kind}`,
      { x, y: place.y },
      { at, text: text(amount), duration: NUMBER_MS, rise: isBoss ? 50 : 32 },
    );
    if (element) this.#numbers.set(`${kind} ${id}`, { since: now, amount, element });
  }

  // The name of the action card a fighter uses, on the edge of their box: above the boss, below
  // the others, where it covers neither name nor health.
  #used(id, name, isBoss, at) {
    const place = this.#place(id);
    if (!place || place.compact) return;
    const y = place.y + (isBoss ? -place.height : place.height) / 2;
    const there = `translate(${place.x}px, ${y}px) translate(-50%, -50%)`;
    const frames = [
      { transform: `${there} scale(0.6)`, opacity: 0 },
      { transform: there, opacity: 1, offset: 0.15 },
      { transform: there, opacity: 1, offset: 0.8 },
      { transform: there, opacity: 0 },
    ];
    this.#effects.play("used", frames, { at, text: name, duration: USED_MS });
  }

  #place(id) {
    const element = this.#box.querySelector(`[data-fighter="${CSS.escape(id)}"]`);
    if (!element) return null;
    const compact = element.parentElement.classList.contains("compact");
    return { ...this.#effects.place(element), compact };
  }
}

export function start({ element, fight: first, assets, clock }) {
  const style = document.createElement("style");
  style.textContent = STYLE;
  const box = document.createElement("div");
  box.className = "tg-panel boss-fight";
  const content = document.createElement("div");
  content.style.display = "contents";
  const layer = document.createElement("div");
  layer.className = "effects";
  box.append(content, layer);
  element.append(style);
  fitScreen(element).append(box);

  const places = new Places();
  const effects = new FightEffects(box, layer, clock);
  let fight = first;
  let seconds = null;
  let drawing = false;

  const timeLeft = () =>
    fight.until === undefined ? null : Math.max(Math.ceil(fight.until - clock.time), 0);

  const draw = () => {
    drawing = false;
    seconds = timeLeft();
    const viewers = withRole(fight, "fighter");
    const amount = fight.detailed_fighters ?? Infinity; // a fight that doesn't say has few
    const { detailed, compact } = places.arrange(viewers, amount, clock.time);
    render(html`<${Fight} ...${{ fight, seconds, detailed, compact, assets }} />`, content);
  };
  // However much happens at the same moment, it is drawn once.
  const drawSoon = () => {
    if (drawing) return;
    drawing = true;
    requestAnimationFrame(draw);
  };

  draw();
  const stopWatching = clock.watch(() => {
    if (timeLeft() !== seconds) drawSoon();
  });

  return {
    show(next) {
      fight = next;
      drawSoon();
    },
    happen(event, now) {
      fight = now;
      if (event.type === "died") clock.at(event.t + DEAD_STAYS_S, drawSoon);
      drawSoon();
      effects.show(event, fight.fighters[event.fighter]);
    },
    async leave() {
      stopWatching();
      await fadeOut(box, fight.fade_ms);
    },
  };
}
