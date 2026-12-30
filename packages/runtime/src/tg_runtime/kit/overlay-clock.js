// The clock of what an overlay shows: follows a clock on the server that can be paused.
//
// The server only sends what its clock shows now and whether it runs; in between, this one
// runs on by itself. It stays a little behind (the buffer), so what the server reports has
// arrived before it has to be shown. When the server pauses, it still catches up to that
// moment. It never goes back: after a pause it waits until it is behind again.

const JUMP_S = 1; // a larger difference isn't a message that took longer
const SMOOTHING = 0.2; // how much of a small difference is corrected per message

export class OverlayClock {
  #now;
  #buffer;
  #offset = null; // server time minus our time
  #limit = Infinity; // where the server paused
  #shown = 0;
  #watchers = new Set();
  #planned = []; // [time, run], by time
  #frame = null;

  // `now` (seconds) can be replaced in tests.
  constructor(bufferSeconds, now = () => performance.now() / 1000) {
    this.#buffer = bufferSeconds;
    this.#now = now;
  }

  // Whether the server has sent a time. Until then, `time` is 0.
  get synced() {
    return this.#offset !== null;
  }

  // What to show now, in seconds. Never goes back.
  get time() {
    if (this.synced) {
      const time = Math.min(this.#now() + this.#offset - this.#buffer, this.#limit);
      this.#shown = Math.max(this.#shown, time);
    }
    return this.#shown;
  }

  sync({ time, running }) {
    const offset = time - this.#now();
    if (!this.synced) this.#shown = time;
    this.time; // up to here, the old time counts
    const difference = this.synced ? offset - this.#offset : Infinity;
    const smooth = running && this.#limit === Infinity && Math.abs(difference) < JUMP_S;
    this.#offset = smooth ? this.#offset + difference * SMOOTHING : offset;
    this.#limit = running ? Infinity : time;
  }

  // Call run(time) for every frame, e.g. to draw a bar. Returns a function that stops it.
  watch(run) {
    this.#watchers.add(run);
    this.#request();
    return () => this.#watchers.delete(run);
  }

  // Call run() once when the shown time reaches `time`; at the next frame if it already has.
  at(time, run) {
    const later = this.#planned.findIndex(([other]) => other > time);
    this.#planned.splice(later < 0 ? this.#planned.length : later, 0, [time, run]);
    this.#request();
  }

  // Forget everything that was to be called.
  stop() {
    this.#watchers.clear();
    this.#planned = [];
  }

  #request() {
    this.#frame ??= requestAnimationFrame(() => {
      this.#frame = null;
      this.#tick();
      if (this.#watchers.size > 0 || this.#planned.length > 0) this.#request();
    });
  }

  #tick() {
    const time = this.time;
    while (this.#planned.length > 0 && this.#planned[0][0] <= time) {
      const [, run] = this.#planned.shift();
      attempt(run);
    }
    for (const run of this.#watchers) attempt(() => run(time));
  }
}

function attempt(run) {
  try {
    run();
  } catch (error) {
    console.error(error); // the others still get their turn
  }
}
