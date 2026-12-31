// A fight between sprites, seen from the side: everybody walks about on their side of the ground,
// takes aim, shoots, runs over to strike, or holds up the card they use. What it gets is described
// in features/cards/docs/combat-overlay.md, its settings in [settings.sprites.look].
//
// A sprite is made of still pictures (head, hands, hat, and what is held) that are moved here.
// Where somebody is and what they do is worked out from the clock for every frame, so a pause
// stops them in the middle of a step, and a reloaded page shows them where they were.

import { Effects, fadeOut, fitScreen, preload } from "/static/common/overlay.js";

const [WIDTH, HEIGHT] = [1920, 1080];
const LABEL_PX = 50; // room for the name below the feet
const FLIGHT_S = 0.14; // how long a shot flies: it arrives when it hits
const LOWER_S = 0.5; // how long somebody stays as they are after they have acted
const RECOIL_S = 0.2;
const RETURN_S = 0.35; // the way back after a strike
const HURT_S = 0.25;
const FALL_S = 0.4;
const WALK_PX_S = 320; // to a new place, e.g. for those who join late
const STROLL_S = 4; // from one stop to the next one
const ARMS_S = 0.15; // how long the arms take back down
const CALM_S = 0.6; // between two flashes of somebody who is hit again and again
const ONE_NUMBER_S = 0.3; // damage within this time is added up, or nobody could read it
const CAPACITIES = [1, 2, 4, 8, 12, 18, 24, 34, 48, 70, 100, 150, 250]; // or all would move for each who joins

const STYLE = `
.sprites { position: absolute; inset: 0; font-size: 16px; }
.sprites .status {
  position: absolute; left: 50%; transform: translateX(-50%); max-width: 60em;
  display: flex; align-items: baseline; gap: 1.5em; padding: 0.5em 1.4em; white-space: nowrap;
}
.sprites .status[hidden] { display: none; }
.sprites h1 { margin: 0; font-size: 1.8em; white-space: normal; text-align: center; }
.sprites .over h1 { color: var(--tg-gold); font-size: 2.3em; }
.sprites .count { font-size: 1.2em; color: var(--tg-muted); }
.sprites .timer { font-size: 1.8em; font-weight: bold; font-variant-numeric: tabular-nums lining-nums; }
.sprites .timer.paused { color: var(--tg-muted); }

.sprites .fighter { position: absolute; left: 0; top: 0; will-change: transform; }
/* 1em is as wide as the head. 0/0 is where the feet are. */
.sprites .figure { position: absolute; will-change: transform; }
.sprites .figure > *, .sprites .arms > * { position: absolute; }
.sprites .figure img { display: block; object-fit: contain; }
.sprites .figure img[hidden] { display: none; }
.sprites .shadow {
  left: -0.45em; top: -0.1em; width: 0.9em; height: 0.2em; border-radius: 50%; background: rgb(0 0 0 / 0.35);
}
.sprites .head { left: -0.5em; top: -1.05em; width: 1em; height: 1em; }
.sprites .head.card {
  box-sizing: border-box; border: 0.05em solid var(--tg-border-strong, #2b2f3a); border-radius: 50%;
  background: var(--tg-panel-2);
}
.sprites .hat { left: -0.6em; top: -1.45em; width: 1.2em; height: 0.65em; object-position: bottom; }
.sprites .arms { left: 0; top: 0; transform-origin: 0 0; will-change: transform; }
.sprites .held { left: -0.15em; top: -0.35em; width: 1em; height: 0.7em; object-position: left; }
.sprites .hand { width: 0.26em; height: 0.26em; left: -0.13em; top: -0.1em; }
.sprites .hand + .hand { left: 0.25em; }
.sprites .hurt .figure { filter: brightness(1.7) sepia(0.6) saturate(3) hue-rotate(-40deg); }
.sprites .boss.hurt .figure { filter: brightness(1.25); }
.sprites .dead .figure { filter: grayscale(1); opacity: 0.5; }

.sprites .label { position: absolute; top: 6px; left: 0; transform: translateX(-50%); text-align: center; }
.sprites .name {
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: #fff; font-weight: bold;
  text-shadow: 0 0 3px #000, 0 0 3px #000, 0 1px 2px #000;
}
.sprites .ally .name { color: var(--tg-gold); }
.sprites .dead .name { opacity: 0.6; text-decoration: line-through; }
.sprites .bar { height: 7px; overflow: hidden; border-radius: 4px; background: rgb(0 0 0 / 0.6); }
.sprites .bar > div { height: 100%; background: var(--tg-success); transform-origin: left; }
.sprites .low > div { background: var(--tg-error); }
.sprites .boss .label { font-size: 1.5em; }
.sprites .boss .bar { height: 14px; border-radius: 7px; }

.sprites .effects { position: absolute; inset: 0; z-index: 5000; pointer-events: none; }
.sprites .shot { width: 42px; height: 6px; border-radius: 3px; background: linear-gradient(90deg, transparent, var(--tg-gold)); }
.sprites .shot.crit { height: 10px; background: linear-gradient(90deg, transparent, var(--tg-error)); }
.sprites .shot.miss { background: linear-gradient(90deg, transparent, #bbb); }
.sprites .flash { border-radius: 50%; background: radial-gradient(#fff, var(--tg-gold) 40%, transparent 70%); }
.sprites .ring { border: 4px solid var(--tg-gold); border-radius: 50%; }
.sprites .ring.shield { border-color: #9fd3ff; }
.sprites .ring.heal { border-color: var(--tg-success); }
.sprites .number, .sprites .used {
  color: #ff7a66; font-size: 26px; font-weight: bold; white-space: nowrap;
  text-shadow: 0 0 4px #000, 0 0 4px #000; font-variant-numeric: tabular-nums lining-nums;
}
.sprites .number.crit { font-size: 36px; }
.sprites .number.heal { color: #8fe388; }
.sprites .used { color: #fff; font-size: 20px; }
`;

const clamp = (value, low = 0, high = 1) => Math.min(Math.max(value, low), high);
const smooth = (part) => part * part * (3 - 2 * part);
const mix = (from, to, part) => from + (to - from) * part;
const radians = (degrees) => (degrees * Math.PI) / 180;
const isMelee = (event) => event.weapon_type === "melee";

// Always the same number from 0 to 1 for the same text: nobody jumps when the page is reloaded.
function chance(text) {
  let hash = 2166136261;
  for (const letter of text) hash = Math.imul(hash ^ letter.codePointAt(0), 16777619);
  hash = Math.imul(hash ^ (hash >>> 15), 2246822507);
  return ((hash ^ (hash >>> 13)) >>> 0) / 2 ** 32;
}

const make = (tag, className, parent) => {
  const element = document.createElement(tag);
  element.className = className;
  if (tag === "img") element.alt = "";
  parent.append(element);
  return element;
};

// How the arms are held: x and y from the feet, in heads, and the angle of what is held.
const LOWERED = { x: 0.1, y: -0.3, angle: radians(30) };
const RAISED = { x: -0.2, y: -1.5, angle: 0 };

// What somebody does with their arms and where they run, before and after its moment. `ready`
// goes from 0 to 1 until `event.t`. To give a card an animation of its own, add it here.
const ANIMATIONS = {
  // Take aim, fire, and keep pointing there for a moment.
  shoot(event, time, ready, angle) {
    const fired = time - (event.t - FLIGHT_S);
    const recoil = fired >= 0 && fired < RECOIL_S ? 1 - fired / RECOIL_S : 0;
    return { arms: { x: 0.15, y: -0.5, angle }, recoil };
  },
  // Run to the target, strike when there, and run back.
  strike(event, time, ready, angle) {
    const after = time - event.t;
    const near = after < 0 ? smooth(ready) : 1 - smooth(clamp(after / RETURN_S));
    const swing = after < 0 ? mix(-110, -90, ready) : mix(-90, 60, clamp(after / 0.1));
    return { arms: { x: 0.2, y: -0.5, angle: angle + radians(swing) }, near };
  },
  // Hold it up: for every card that is no weapon.
  use() {
    return { arms: RAISED };
  },
};

const animationOf = (event) => {
  if (event.type === "action") return ANIMATIONS.use;
  return isMelee(event) ? ANIMATIONS.strike : ANIMATIONS.shoot;
};

const liftOf = ({ event, from }, time) => {
  if (time < from) return 0;
  const up = clamp((2 * (time - from)) / Math.max(event.t - from, 0.001));
  return smooth(up) * smooth(clamp((event.t + LOWER_S - time) / ARMS_S));
};

class Sprite {
  home = { x: 0, y: 0, reach: { x: 0, y: 0 } };
  size = 100;
  place = null; // where they stand, without running to a target
  now = { x: 0, y: 0 }; // where they are
  #parts = {};
  #acts = []; // what they do: { event, from }
  #hurtAt = -Infinity;
  #deadAt = null;
  #held;

  constructor(id, fighter, assets, layer) {
    this.id = id;
    this.fighter = fighter;
    this.assets = assets;
    this.boss = fighter.role === "boss";
    this.flip = fighter.side === 0 ? 1 : -1;
    const root = make("div", `fighter ${fighter.role}`, layer);
    root.dataset.fighter = id;
    const shadow = make("div", "figure", root);
    make("div", "shadow", shadow);
    const figure = make("div", "figure", root);
    const { sprite } = fighter;
    const head = make("img", sprite?.head ? "head" : "head card", figure);
    head.src = `${assets}/${sprite?.head ?? fighter.image}`;
    if (sprite?.hat) make("img", "hat", figure).src = `${assets}/${sprite.hat}`;
    const arms = make("div", "arms", figure);
    const held = make("img", "held", arms);
    held.hidden = true;
    if (sprite) {
      for (let i = 0; i < 2; i++) make("img", "hand", arms).src = `${assets}/${sprite.hand}`;
    }
    const label = make("div", "label", root);
    make("div", "name", label).textContent = fighter.label
      ? `${fighter.label} ${fighter.name}` : fighter.name;
    const bar = make("div", "bar", label);
    this.#parts = { root, shadow, figure, arms, held, label, bar, health: make("div", "", bar) };
    this.#hold(sprite?.held);
    this.update(fighter, -Infinity);
  }

  // The middle of the body.
  get middle() {
    return { x: this.now.x, y: this.now.y - this.size * 0.55 };
  }

  resize(home, size) {
    this.home = home;
    this.size = size;
    const { shadow, figure, label } = this.#parts;
    for (const part of [shadow, figure]) part.style.fontSize = `${size}px`;
    label.style.width = `${Math.round(size * (this.boss ? 1.1 : 1.05))}px`;
    if (!this.boss) label.style.fontSize = `${clamp(size / 6, 14, 20)}px`;
  }

  update(fighter, time) {
    this.fighter = fighter;
    if (fighter.alive === false) this.#deadAt ??= time;
    else this.#deadAt = null;
    const { root, bar, health } = this.#parts;
    const part = fighter.max_health ? clamp(fighter.health / fighter.max_health) : 1;
    health.style.transform = `scaleX(${part})`;
    bar.classList.toggle("low", part < 0.3);
    root.classList.toggle("dead", fighter.alive === false);
  }

  act(event, from) {
    this.#acts.push({ event, from });
  }

  hurt(time) {
    if (time - this.#hurtAt >= CALM_S) this.#hurtAt = time;
  }

  // Everything about them at `time`. `find`: the sprite with a key.
  draw(time, passed, find, wander, cheers) {
    const dead = this.#deadAt !== null;
    if (!dead || !this.place) this.#walk(time, passed, wander);
    const walking = this.moved > 20 * passed && passed > 0;
    let { x, y } = this.place;

    this.#acts = this.#acts.filter(({ event }) => time < event.t + LOWER_S);
    const act = dead ? null : this.#acts.findLast(({ from }) => from <= time);
    let pose = { arms: cheers && !dead ? RAISED : LOWERED };
    if (act) {
      const { event, from } = act;
      this.#hold(event.held);
      const target = event.type === "attack" ? find(event.fighter) : null;
      const to = target?.middle ?? { x: x + this.flip, y: 0 };
      const angle = target ? Math.atan2(to.y - this.middle.y, Math.abs(to.x - this.middle.x)) : 0;
      const ready = clamp((time - from) / Math.max(event.t - from, 0.001));
      pose = animationOf(event)(event, time, ready, angle);
      // Arms go up to act and down afterwards, unless they were up already.
      const lift = Math.max(...this.#acts.map((one) => liftOf(one, time)));
      pose.arms = Object.fromEntries(Object.entries(pose.arms)
        .map(([key, value]) => [key, mix(LOWERED[key], value, lift)]));
      if (pose.near && target) {
        const stop = target.now.x - this.flip * (target.size + this.size) * 0.5;
        x = mix(x, stop, pose.near);
        y = mix(y, target.now.y + 1, pose.near);
      }
    }
    const hurt = clamp(1 - (time - this.#hurtAt) / HURT_S);
    if (hurt < 1 || time === this.#hurtAt) x -= this.flip * hurt * this.size * 0.12;
    this.now = { x, y };

    const step = time * 11 + chance(this.id) * 6;
    let up = walking ? Math.abs(Math.sin(step)) * 0.08 : 0;
    if (cheers && !dead) up = Math.abs(Math.sin(step * 0.6)) * 0.3;
    const lean = walking ? Math.sin(step) * 0.05 : 0;
    const fallen = dead ? smooth(clamp((time - this.#deadAt) / FALL_S)) : 0;

    const { root, figure, arms } = this.#parts;
    root.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
    root.style.zIndex = Math.round(y);
    root.classList.toggle("hurt", !dead && hurt > 0.4 && time >= this.#hurtAt);
    figure.style.transform =
      `scaleX(${this.flip}) translateY(${-up}em) rotate(${lean - (fallen * Math.PI) / 2}rad)`;
    const { arms: { x: ax, y: ay, angle }, recoil = 0 } = pose;
    arms.style.transform =
      `translate(${ax}em, ${ay}em) rotate(${angle - recoil * 0.25}rad) translateX(${-recoil * 0.18}em)`;
  }

  // Strolls around their place; to another place, they walk.
  #walk(time, passed, wander) {
    const stops = time / STROLL_S + chance(this.id);
    const stop = Math.floor(stops);
    const part = smooth(clamp((stops - stop) * 2)); // then they stand there for as long
    const offset = (axis) => {
      const at = (n) => (chance(`${axis} ${n} ${this.id}`) * 2 - 1) * this.home.reach[axis] * wander;
      return this.home[axis] + mix(at(stop), at(stop + 1), part);
    };
    const goal = { x: offset("x"), y: offset("y") };
    const from = this.place ?? goal;
    const way = Math.hypot(goal.x - from.x, goal.y - from.y);
    const share = way > 0 ? clamp((WALK_PX_S * passed) / way) : 1;
    this.place = { x: mix(from.x, goal.x, share), y: mix(from.y, goal.y, share) };
    this.moved = way * share;
  }

  #hold(path) {
    if (path === this.#held) return;
    this.#held = path;
    const { held } = this.#parts;
    held.hidden = !path;
    if (path) held.src = `${this.assets}/${path}`;
  }

  remove() {
    this.#parts.root.remove();
  }
}

// Places for everybody on one side: rows that begin in the middle of the screen.
function arrange(sprites, [left, right], look) {
  const amount = CAPACITIES.find((size) => size >= sprites.length) ?? sprites.length;
  const [top, bottom] = [HEIGHT - look.ground_height, HEIGHT - LABEL_PX];
  const boss = sprites.some((sprite) => sprite.boss);
  let best = null;
  for (let rows = 1; rows <= Math.min(amount, 8); rows++) {
    const width = (right - left) / Math.ceil(amount / rows);
    const height = (bottom - top) / rows;
    const size = Math.min(boss ? look.boss_size : look.fighter_size, width * 0.9, boss ? Infinity : height / 0.75);
    if (!best || size > best.size) best = { rows, width, height, size };
  }
  const { rows, width, height, size } = best;
  const reach = { x: Math.min(width * 0.45, 130), y: Math.min(height * 0.35, 40) };
  sprites.forEach((sprite, i) => {
    const row = i % rows;
    const along = (Math.floor(i / rows) + 0.5 + (rows > 1 ? ((row % 2) - 0.5) * 0.4 : 0)) * width;
    const x = sprite.flip === 1 ? right - along : left + along;
    sprite.resize({ x, y: top + (row + 0.5) * height, reach }, size);
  });
}

const clockText = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export async function start({ element, fight: first, assets, clock }) {
  const { look } = first;
  const style = make("style", "", element);
  style.textContent = STYLE;
  const box = make("div", "sprites", fitScreen(element, { width: WIDTH, height: HEIGHT }));
  const status = make("div", "tg-panel status", box);
  status.style.bottom = `${look.ground_height + look.fighter_size * 1.6}px`;
  const [count, headline, timer] = [["div", "count"], ["h1", ""], ["div", "timer"]]
    .map(([tag, name]) => make(tag, name, status));
  const layer = make("div", "effects", box);
  const effects = new Effects(layer, { clock });
  const sprites = new Map();
  const numbers = new Map(); // the last number over somebody, while more is added to it
  let fight = first;
  let last = null;

  const find = (id) => sprites.get(id);
  const pictures = (now) => Object.values(now.fighters).flatMap(({ image, sprite }) =>
    [sprite?.head ?? image, sprite?.hand, sprite?.hat, sprite?.held].filter(Boolean));
  const load = (paths) => preload(paths.map((path) => `${assets}/${path}`));

  const setText = (part, text) => {
    if (part.textContent !== text) part.textContent = text;
    part.hidden = !text;
  };

  const show = (now, time) => {
    fight = now;
    let changed = false;
    for (const [id, sprite] of sprites) {
      if (id in fight.fighters) continue;
      sprite.remove();
      sprites.delete(id);
      changed = true;
    }
    for (const [id, fighter] of Object.entries(fight.fighters)) {
      const known = sprites.get(id);
      if (known) {
        known.update(fighter, time);
        continue;
      }
      const sprite = new Sprite(id, fighter, assets, box);
      if (last !== null) { // they come in from outside
        sprite.place = { x: fighter.side === 0 ? -150 : WIDTH + 150, y: HEIGHT - look.ground_height / 2 };
      }
      sprites.set(id, sprite);
      changed = true;
    }
    if (changed) {
      const all = [...sprites.values()];
      const boss = all.some((sprite) => sprite.boss);
      const sides = boss ? [[60, 1180], [1300, 1860]] : [[60, 900], [1020, 1860]];
      sides.forEach((range, side) => {
        const there = all.filter(({ fighter }) => Math.min(fighter.side, 1) === side);
        if (there.length > 0) arrange(there, range, look);
      });
    }
    setText(headline, fight.headline ?? "");
    setText(count, fight.count ?? "");
    status.classList.toggle("over", fight.phase === "over");
    timer.classList.toggle("paused", fight.paused === true);
  };

  const winner = () => fight.winner ?? { won: 0, lost: 1 }[fight.outcome];

  const draw = (time) => {
    const passed = last === null ? 0 : Math.max(time - last, 0);
    const wins = fight.phase === "over" ? winner() : undefined;
    for (const sprite of sprites.values()) {
      sprite.draw(time, passed, find, look.wander, wins === sprite.fighter.side);
    }
    last = time;
    const timed = fight.until !== undefined && fight.headline;
    setText(timer, timed ? clockText(Math.max(Math.ceil(fight.until - time), 0)) : "");
    status.hidden = headline.hidden && count.hidden;
  };

  const number = (id, event) => {
    const sprite = find(id);
    const kind = event.type === "heal" ? "heal" : "damage";
    const before = numbers.get(`${kind} ${id}`);
    const text = (sum) => event.text ?? `${kind === "heal" ? "+" : "-"}${Math.round(sum)}`;
    if (!event.text && before && event.t - before.since < ONE_NUMBER_S) {
      before.amount += event.amount;
      before.element.textContent = text(before.amount);
      return;
    }
    const crit = event.outcome === "crit" ? " crit" : "";
    const x = sprite.now.x + (chance(`${event.t} ${id}`) - 0.5) * sprite.size * 0.5;
    const made = effects.float(`number ${kind}${crit}`, { x, y: sprite.now.y - sprite.size * 1.2 },
      { at: event.t, text: text(event.amount), rise: 45 });
    if (made) numbers.set(`${kind} ${id}`, { since: event.t, amount: event.amount, element: made });
  };

  const ring = (name, sprite, at) => {
    const element = effects.play(`ring ${name}`, ["0.4", "1.2"].map((scale, i) => ({
      transform: `translate(${sprite.middle.x}px, ${sprite.middle.y}px) translate(-50%, -50%) scale(${scale})`,
      opacity: 1 - i,
    })), { at, duration: 450, easing: "ease-out" });
    if (element) element.style.width = element.style.height = `${sprite.size * 1.3}px`;
  };

  const fire = (event) => {
    const [by, target] = [find(event.by), find(event.fighter)];
    if (!by || !target) return;
    const at = event.t - FLIGHT_S;
    const angle = Math.atan2(target.middle.y - by.middle.y, target.middle.x - by.middle.x);
    const from = {
      x: by.now.x + Math.cos(angle) * by.size * 0.9 + by.flip * by.size * 0.1,
      y: by.now.y - by.size * 0.5 + Math.sin(angle) * by.size * 0.9,
    };
    const missed = event.outcome === "miss";
    const to = missed
      ? { x: target.middle.x + by.flip * 260, y: target.middle.y - target.size * 0.75 }
      : target.middle;
    effects.fly(`shot ${event.outcome}`, from, to, { at, duration: FLIGHT_S * (missed ? 1500 : 1000) });
    const flash = effects.play("flash", [1, 0].map((opacity) => ({
      opacity, transform: `translate(${from.x}px, ${from.y}px) translate(-50%, -50%)`,
    })), { at, duration: 120 });
    if (flash) flash.style.width = flash.style.height = `${by.size * 0.4}px`;
  };

  await load(pictures(first));
  show(first, -Infinity);
  draw(clock.time);
  const stopWatching = clock.watch(draw);

  return {
    expect(event) {
      if (event.type !== "attack" && event.type !== "action") return;
      if (event.held) load([event.held]);
      const ready = event.type === "attack" && !isMelee(event) ? FLIGHT_S : 0;
      const from = event.t - ready - look.aim_ms / 1000;
      // Known too late for that: they are quicker. Known after it: it is over already.
      const late = clock.time > from && clock.time < event.t - ready;
      find(event.by ?? event.fighter)?.act(event, late ? clock.time : from);
      if (ready > 0) clock.at(event.t - ready, () => fire(event));
    },
    show(next) {
      load(pictures(next));
      show(next, clock.time);
    },
    happen(event, now) {
      fight = now;
      const sprite = find(event.fighter);
      if (!sprite) return;
      sprite.update(now.fighters[event.fighter], event.t);
      if (event.type === "action") {
        ring("", sprite, event.t);
        effects.float("used", { x: sprite.now.x, y: sprite.now.y - sprite.size * 1.7 },
          { at: event.t, text: event.name, duration: 1200, rise: 15 });
      }
      if (event.outcome === "blocked") ring("shield", sprite, event.t);
      if (event.type === "heal" || event.type === "saved") ring("heal", sprite, event.t);
      if (event.amount > 0) {
        if (event.type !== "heal") sprite.hurt(event.t);
        number(event.fighter, event);
      }
    },
    async leave() {
      stopWatching();
      await fadeOut(box, fight.fade_ms);
    },
  };
}
