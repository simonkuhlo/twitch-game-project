// The demo overlay (/o/overlay/demo), to try feature overlays: `demo` in the console of
// `tgame dev`. Replace it with assets/overlay/overlays/demo.js.
//
// state: { title, seconds, paused }, or {} while nothing is shown. The clock starts at 0.

import { Effects, fadeOut, fitScreen } from "/static/common/overlay.js";

const STYLE = `
  .demo { position: absolute; left: 50%; bottom: 60px; translate: -50%; width: 420px; padding: 24px 40px;
    text-align: center; animation: tg-pop-in 400ms var(--tg-ease-pop) both; }
  .demo b { font-size: 24px; color: var(--tg-muted); }
  .demo strong { display: block; font-size: 80px; line-height: 1.1; color: var(--tg-accent);
    font-variant-numeric: tabular-nums lining-nums; }
  .demo.paused strong { color: var(--tg-muted); }
  .demo-effects { position: absolute; inset: 0; }
  .demo-tick { font: bold 40px var(--tg-font); color: var(--tg-gold); }`;

export function start({ element, state: first, clock }) {
  const screen = fitScreen(element);
  const style = document.createElement("style");
  style.textContent = STYLE;
  const layer = document.createElement("div");
  layer.className = "demo-effects";
  screen.append(style, layer);
  const effects = new Effects(layer, { clock });

  let state = {};
  let box = null;
  let shown = null; // the number on the screen

  const draw = (next) => {
    if (box && next.title !== state.title) {
      fadeOut(box);
      box = null;
    }
    state = next;
    if (!state.title) return;
    if (!box) {
      box = document.createElement("div");
      box.className = "demo tg-panel";
      box.append(document.createElement("b"), document.createElement("strong"));
      box.firstChild.textContent = state.title;
      screen.prepend(box);
      shown = null;
    }
    box.classList.toggle("paused", state.paused);
  };

  clock.watch((time) => {
    if (!box) return;
    const number = Math.ceil(Math.max(state.seconds - time, 0));
    if (number === shown) return;
    const label = box.querySelector("strong");
    label.textContent = number;
    if (shown !== null) effects.float("demo-tick", effects.place(label), { text: "-1", rise: 120 });
    shown = number;
  });

  draw(first);
  return { update: draw };
}
