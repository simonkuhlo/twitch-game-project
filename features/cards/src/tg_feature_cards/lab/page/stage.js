// Plays a fight in the lab: the overlay's own script (combat.js) gets the same state and events
// as on stream, but from a clock that can be paused, slowed down and set to any moment.

import { OverlayClock } from "/static/common/overlay-clock.js";

const ASSETS = "/assets";
const AHEAD_S = 0.5; // how early the script gets to know things, like on the overlay
const BEFORE_S = 3; // what happened this long before a moment may still be seen at it
const ENTRANCE_S = 1; // after this, whatever a view does when it appears is over

const { start } = await import(`${ASSETS}/overlays/combat.js`);
const stage = document.getElementById("stage");

export class Player {
  steps = [];
  playing = true;
  rate = 1;
  #end = 0;
  #position = 0; // seconds, at #since
  #since = performance.now();
  #run = null; // what is on the stage: { script, clock, element, next }
  #shown = 0; // the newest request to show something

  // Never later than the end.
  get time() {
    const passed = this.playing ? ((performance.now() - this.#since) / 1000) * this.rate : 0;
    return Math.min(this.#position + passed, this.#end);
  }

  get over() {
    return this.time >= this.#end;
  }

  set({ playing = this.playing, rate = this.rate }) {
    const { time } = this;
    Object.assign(this, { playing, rate });
    this.#move(time);
  }

  #move(time) {
    this.#position = Math.min(Math.max(time, 0), this.#end);
    this.#since = performance.now();
  }

  async load({ steps, end }, time) {
    this.steps = steps;
    this.#end = end;
    await this.seek(time);
  }

  // Everything is made anew as it is at `time`: begun a little earlier, so that what is still
  // going on then is there, too.
  async seek(time) {
    this.#move(time);
    const id = ++this.#shown;
    const element = document.createElement("div");
    Object.assign(element.style, { position: "absolute", inset: 0 });
    stage.append(element);
    const from = this.time - BEFORE_S;
    const first = Math.max(this.steps.findLastIndex(({ state }) => state.time <= from), 0);
    const clock = new OverlayClock(0, () => this.time);
    clock.sync({ time: this.time, running: true });
    let script;
    try {
      script = await start({ element, state: this.steps[first].state, assets: ASSETS, clock });
    } catch (error) {
      element.remove();
      throw error;
    }
    if (id !== this.#shown) { // something else was wanted meanwhile
      clock.stop();
      element.remove();
      return;
    }
    if (this.time > ENTRANCE_S) {
      for (const animation of element.getAnimations({ subtree: true })) {
        if (animation.effect.getTiming().iterations !== Infinity) animation.finish();
      }
    }
    this.#run?.clock.stop();
    this.#run?.element.remove();
    this.#run = { script, clock, element, next: first + 1 };
    this.tick();
  }

  // Once per frame.
  tick() {
    const run = this.#run;
    if (!run) return;
    while (this.steps[run.next]?.state.time <= this.time + AHEAD_S) {
      const { state, events } = this.steps[run.next++];
      run.script.update(state, events).catch(console.error);
    }
    for (const animation of run.element.getAnimations({ subtree: true })) {
      const { iterations } = animation.effect.getTiming();
      // What goes round and round has no time of its own: it looks the same at every speed.
      if (iterations !== Infinity) animation.playbackRate = this.rate;
      if (!this.playing && animation instanceof CSSTransition) animation.finish(); // it stands still
      else if (!this.playing && animation.playState === "running") animation.pause();
      if (this.playing && animation.playState === "paused") animation.play();
    }
  }
}
