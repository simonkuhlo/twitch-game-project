// The overlay's own live cue (overlay.countdown), to try live cues: `countdown` in the console
// of `tgame dev`. Replace it with assets/overlay/cues/countdown.js.
//
// state: { seconds, paused }. The clock starts at 0 and stands still while paused.

const LOOK = `
<style>
  .overlay-countdown { padding: 20px 48px; text-align: center; }
  .overlay-countdown.starts { animation: tg-pop-in 400ms var(--tg-ease-pop) both; }
  .overlay-countdown.ends { animation: tg-fade-out 600ms 400ms forwards; }
  .overlay-countdown strong {
    display: block; font-size: 72px; line-height: 1; margin-bottom: 14px;
    font-variant-numeric: tabular-nums lining-nums; color: var(--tg-accent);
  }
  .overlay-countdown.paused strong { color: var(--tg-muted); }
  .overlay-countdown .bar { width: 320px; height: 10px; border-radius: 5px; background: var(--tg-track); }
  .overlay-countdown .left { height: 100%; border-radius: 5px; background: var(--tg-accent); }
</style>
<div class="tg-panel overlay-countdown starts">
  <strong></strong>
  <div class="bar"><div class="left"></div></div>
</div>`;

export function start({ element, state, clock }) {
  element.innerHTML = LOOK;
  const box = element.querySelector(".overlay-countdown");
  const number = element.querySelector("strong");
  const left = element.querySelector(".left");

  const draw = (current) => box.classList.toggle("paused", current.paused);
  draw(state);
  clock.watch((time) => {
    const rest = Math.max(state.seconds - time, 0);
    number.textContent = Math.ceil(rest);
    left.style.width = `${(100 * rest) / state.seconds}%`;
  });

  return {
    update: draw,
    end() {
      box.classList.replace("starts", "ends");
      return new Promise((resolve) => setTimeout(resolve, 1000));
    },
  };
}
