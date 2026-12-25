// Live cues: drawn by a script of the feature, kept up to date until the server ends them.
//
// The script is an ES module that exports start(cue) and returns what reacts to changes:
//
//   export function start({ element, state, assets, clock }) {
//     return {
//       update(state, events) {},   // the whole new state, and what happened
//       end(state) {},              // show an ending; the cue is removed when this is done
//     };
//   }

import { CueClock } from "/static/common/cue-clock.js";

// Without a connection nobody could end them, e.g. after the game was closed.
const REMOVE_AFTER_DISCONNECTED_MS = 5000;
const LONGEST_END_MS = 15000;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const isTable = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

// A JSON merge patch (RFC 7396), like merge_patch in tg_runtime/live_cues.py.
function mergePatch(state, changes) {
  const merged = { ...state };
  for (const [key, value] of Object.entries(changes)) {
    if (value === null) delete merged[key];
    else if (isTable(value)) merged[key] = mergePatch(isTable(merged[key]) ? merged[key] : {}, value);
    else merged[key] = value;
  }
  return merged;
}

class LiveCue {
  #message;
  #state;
  #handlers = {};
  #steps; // everything the script is told, one after another, also while it is still loading
  #removed = false;

  constructor(stage, message) {
    this.#message = message;
    this.#state = message.state;
    this.clock = new CueClock(message.buffer_ms / 1000);
    if (message.clock) this.clock.sync(message.clock);
    this.element = document.createElement("div");
    this.element.className = "cue";
    this.element.dataset.cue = message.cue;
    stage.append(this.element);
    this.#steps = this.#start().catch((error) => {
      this.#report(error);
      this.remove();
    });
  }

  async #start() {
    const { script_url: url, assets_url: assets, id } = this.#message;
    // The id makes the browser load the script again for every cue, so changes show up.
    const script = await import(`${url}?live=${id}`);
    if (this.#removed) return;
    const { element, clock } = this;
    this.#handlers = (await script.start({ element, state: this.#state, assets, clock })) ?? {};
  }

  // A failing script must not stop anything else, not even its own next step.
  #then(step) {
    this.#steps = this.#steps
      .then(() => (this.#removed ? undefined : step()))
      .catch((error) => this.#report(error));
  }

  #report(error) {
    console.error(`Live cue ${this.#message.cue}:`, error);
  }

  // The state is known again after a lost connection.
  replace({ state, clock }) {
    if (clock) this.clock.sync(clock);
    this.#then(() => {
      this.#state = state;
      return this.#handlers.update?.(state, []);
    });
  }

  update({ changes, events, clock }) {
    if (clock) this.clock.sync(clock);
    this.#then(() => {
      this.#state = mergePatch(this.#state, changes);
      return this.#handlers.update?.(this.#state, events);
    });
  }

  end({ changes }) {
    this.#then(async () => {
      if (this.clock.synced) await sleep(this.#message.buffer_ms); // what is shown is behind
      if (this.#removed) return;
      this.#state = mergePatch(this.#state, changes);
      await Promise.race([this.#handlers.end?.(this.#state), sleep(LONGEST_END_MS)]);
    });
    this.#steps = this.#steps.then(() => this.remove());
  }

  remove() {
    this.#removed = true;
    this.clock.stop();
    this.element.remove();
  }
}

export class LiveCues {
  #stage;
  #cues = new Map(); // id → LiveCue, without those that are ending
  #timer = null;

  constructor(stage) {
    this.#stage = stage;
  }

  receive(message) {
    switch (message.type) {
      case "live_cues": { // the first message of a connection: all there are
        clearTimeout(this.#timer);
        this.#timer = null;
        const ids = new Set(message.cues.map((cue) => cue.id));
        this.#removeAll((id) => !ids.has(id));
        message.cues.forEach((cue) => this.#show(cue));
        break;
      }
      case "live_start":
        this.#show(message);
        break;
      case "live_update":
        this.#cues.get(message.id)?.update(message);
        break;
      case "live_end":
        this.#cues.get(message.id)?.end(message);
        this.#cues.delete(message.id);
        break;
    }
  }

  disconnected() {
    // Every failed attempt to connect again ends up here too: only the first loss counts.
    this.#timer ??= setTimeout(() => this.#removeAll(() => true), REMOVE_AFTER_DISCONNECTED_MS);
  }

  #show(message) {
    const shown = this.#cues.get(message.id);
    if (shown) shown.replace(message);
    else this.#cues.set(message.id, new LiveCue(this.#stage, message));
  }

  #removeAll(which) {
    for (const [id, cue] of this.#cues) {
      if (!which(id)) continue;
      cue.remove();
      this.#cues.delete(id);
    }
  }
}
