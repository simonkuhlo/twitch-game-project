// Building blocks for the scripts of feature overlays: a screen of a fixed size, loading images
// ahead, and short-lived effects. Each can be used without the others. See
// docs/guide/overlay.md#building-blocks-for-scripts.

const FADE_MS = 400;
const LATE_S = 1;

// A box of a fixed size, scaled to fill `element` and centered in it. Whatever the size of the
// OBS source, positions and sizes inside are pixels of a width × height screen.
export function fitScreen(element, { width = 1920, height = 1080 } = {}) {
  const screen = document.createElement("div");
  Object.assign(screen.style, {
    position: "absolute", left: "50%", top: "50%", width: `${width}px`, height: `${height}px`,
  });
  const fit = () => {
    const scale = Math.min(element.clientWidth / width, element.clientHeight / height);
    screen.style.transform = `translate(-50%, -50%) scale(${scale})`;
  };
  element.append(screen);
  fit();
  new ResizeObserver(fit).observe(element);
  return screen;
}

const loaded = new Map(); // url → { image, ready }: kept, so the browser doesn't drop them

// Load images before they are needed. Done when all are there; a missing one is only reported.
export async function preload(urls) {
  await Promise.all([...new Set(urls)].map((url) => {
    if (!loaded.has(url)) {
      const image = new Image();
      image.src = url;
      const ready = image.decode().catch(() => {
        loaded.delete(url); // it may be there the next time
        console.warn(`The image ${url} can't be loaded`);
      });
      loaded.set(url, { image, ready });
    }
    return loaded.get(url).ready;
  }));
}

// Fade an element out and remove it.
export async function fadeOut(element, duration = FADE_MS) {
  await finished(element.animate([{ opacity: 0 }], { duration, fill: "forwards" }));
  element.remove();
}

// Elements that move or fade for a moment and are gone. They live in `layer`, which has to be
// positioned (e.g. position: absolute; inset: 0) and lie on top of what they belong to.
export class Effects {
  #layer;
  #clock;
  #lateAfter;

  // With the overlay's `clock`, an effect whose time `at` is over for more than `lateAfter`
  // seconds isn't shown any more, e.g. after OBS had hidden the page for a while.
  constructor(layer, { clock = null, lateAfter = LATE_S } = {}) {
    this.#layer = layer;
    this.#clock = clock;
    this.#lateAfter = lateAfter;
  }

  // Where an element is on the layer: { x, y } is its middle.
  place(element) {
    const layer = this.#layer.getBoundingClientRect();
    const box = element.getBoundingClientRect();
    const scale = layer.width / this.#layer.offsetWidth || 1; // of the screen it is on
    return {
      x: (box.left + box.width / 2 - layer.left) / scale,
      y: (box.top + box.height / 2 - layer.top) / scale,
      width: box.width / scale,
      height: box.height / scale,
    };
  }

  // Show an element with the CSS class `name` while it is animated (`frames` as for
  // Element.animate). Returns it, or null if it is too late for it.
  play(name, frames, { at, text = "", duration = 1000, easing = "linear" } = {}) {
    if (this.#clock && at !== undefined && this.#clock.time - at > this.#lateAfter) return null;
    const element = document.createElement("div");
    element.className = name;
    element.textContent = text;
    Object.assign(element.style, { position: "absolute", left: 0, top: 0 });
    this.#layer.append(element);
    finished(element.animate(frames, { duration, easing, fill: "both" }))
      .then(() => element.remove());
    return element;
  }

  // From one place to another, turned into the direction it flies.
  fly(name, from, to, { duration = 150, ...options } = {}) {
    const angle = Math.atan2(to.y - from.y, to.x - from.x);
    const frames = [from, to].map((place) => ({ transform: `${centered(place)} rotate(${angle}rad)` }));
    return this.play(name, frames, { duration, ...options });
  }

  // Rises by `rise` pixels and fades, e.g. a number over somebody.
  float(name, place, { rise = 40, duration = 1000, easing = "ease-out", ...options } = {}) {
    const up = (part) => centered({ x: place.x, y: place.y - rise * part });
    const frames = [
      { transform: up(0), opacity: 1 },
      { transform: up(0.7), opacity: 1, offset: 0.7 },
      { transform: up(1), opacity: 0 },
    ];
    return this.play(name, frames, { duration, easing, ...options });
  }

  // Remove everything that is still there.
  clear() {
    this.#layer.replaceChildren();
  }
}

const centered = ({ x, y }) => `translate(${x}px, ${y}px) translate(-50%, -50%)`;

// An animation that is cancelled is over, too.
const finished = (animation) => animation.finished.catch(() => {});
