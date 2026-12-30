// The page of a feature overlay (/o/<feature>/<overlay>). The feature's script is loaded once and
// draws everything, see docs/guide/overlay.md#feature-overlays:
//
//   export function start({ element, state, assets, clock }) {
//     return {
//       update(state, events) {},   // the whole new state, and what happened. {}: show nothing
//       stage(taken) {},            // another overlay has the stage now, or not any more
//     };
//   }

import { OverlayClock } from "/static/common/overlay-clock.js";
import { connect } from "./connection.js";
import { mergePatch } from "./merge-patch.js";

// Without a connection nobody could remove what is shown, e.g. after the game was closed.
const CLEAR_AFTER_DISCONNECTED_MS = 5000;

// Added to the buffer before something new is shown: what happened in the very last moment needs
// a frame to be drawn.
const LAST_FRAMES_MS = 50;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// The clock the script gets. Everything new that is shown has a clock of its own behind it.
class ScriptClock {
  #clock = new OverlayClock(0);
  #watchers = new Set();

  get time() {
    return this.#clock.time;
  }

  watch(run) {
    const watcher = { run, stop: this.#clock.watch(run) };
    this.#watchers.add(watcher);
    return () => {
      watcher.stop();
      this.#watchers.delete(watcher);
    };
  }

  at(time, run) {
    this.#clock.at(time, run);
  }

  // What was planned with at() is forgotten: it belonged to what was shown before.
  use(clock) {
    this.#clock.stop();
    this.#clock = clock;
    for (const watcher of this.#watchers) watcher.stop = clock.watch(watcher.run);
  }
}

class FeatureOverlay {
  #element;
  #clock = new ScriptClock();
  #received = null; // the clock of the last thing the server showed; #clock follows later
  #run = null;
  #state = {};
  #stageTaken = false;
  #address = null; // of the script and the assets
  #script = null; // what start() returned
  #buffer = 0; // ms
  #steps = Promise.resolve(); // everything the script is told, one after another
  #timer = null;

  constructor(element) {
    this.#element = element;
  }

  receive(message) {
    switch (message.type) {
      case "overlay":
        clearTimeout(this.#timer);
        this.#timer = null;
        this.#show(message);
        this.#stage(message.stage_taken);
        break;
      case "update":
        this.#sync(message.clock);
        this.#tell(mergeInto(message.changes), message.events);
        break;
      case "stage":
        this.#stage(message.taken);
        break;
    }
  }

  disconnected() {
    // Every failed attempt to connect again ends up here too: only the first loss counts.
    this.#timer ??= setTimeout(() => {
      this.#run = null;
      this.#begin(new OverlayClock(0), 0);
      if (this.#address) this.#tell(() => ({}));
    }, CLEAR_AFTER_DISCONNECTED_MS);
  }

  #show(message) {
    if (message.run !== this.#run) {
      const clock = new OverlayClock(message.buffer_ms / 1000);
      this.#begin(clock, this.#received?.synced ? this.#buffer + LAST_FRAMES_MS : 0); // what is shown is behind
      this.#run = message.run;
      this.#buffer = message.buffer_ms;
    }
    this.#sync(message.clock);
    this.#address = { script: message.script_url, assets: message.assets_url };
    this.#tell(() => message.state);
  }

  // Something new, with a clock of its own, `wait` ms from now.
  #begin(clock, wait) {
    this.#received = clock;
    this.#then(async () => {
      if (wait) await sleep(wait);
      this.#clock.use(clock);
    });
  }

  #sync(clock) {
    if (clock) this.#received.sync(clock);
  }

  #tell(change, events = []) {
    this.#then(async () => {
      this.#state = change(this.#state);
      if (this.#script) await this.#script.update?.(this.#state, events);
      else await this.#start();
    });
  }

  // If the script fails to start, the next change is another chance.
  async #start() {
    const script = await import(this.#address.script);
    this.#element.replaceChildren();
    const { assets } = this.#address;
    const context = { element: this.#element, state: this.#state, assets, clock: this.#clock };
    this.#script = (await script.start(context)) ?? {};
    if (this.#stageTaken) await this.#script.stage?.(true);
  }

  #stage(taken) {
    this.#then(() => {
      if (taken === this.#stageTaken) return undefined;
      this.#stageTaken = taken;
      return this.#script?.stage?.(taken);
    });
  }

  // A failing script must not keep its own next step from happening.
  #then(step) {
    this.#steps = this.#steps.then(step).catch((error) => {
      console.error(`Overlay ${location.pathname}:`, error);
    });
  }
}

const mergeInto = (changes) => (state) => mergePatch(state, changes);

const overlay = new FeatureOverlay(document.getElementById("overlay"));
document.title = location.pathname.split("/").slice(2).join(": ");
connect(`/ws${location.pathname.slice(2)}`, {
  onMessage: (message) => overlay.receive(message),
  onLost: () => overlay.disconnected(),
});
