# Overlay

The overlay is a web page, `http://127.0.0.1:8090/` by default, that you add to OBS as a Browser Source ([how](getting-started.md#add-the-overlay-to-obs)). It is transparent and shows **cues**: short pieces of presentation, such as "Alice opened the Starter Pack" with the cards she got, that features trigger. A [live cue](#live-cues) stays and changes until the feature ends it. Features with something bigger to show have [overlays of their own](#feature-overlays), each a page and a Browser Source of its own.

| | For | Drawn by |
|--|-----|----------|
| [Cue](#how-a-cue-is-shown) | A short message that is over by itself: a pack was opened, somebody won | An HTML template |
| [Live cue](#live-cues) | Something that changes and has no fixed end, in the stack with the other cues | A script, started for each one |
| [Feature overlay](#feature-overlays) | Something big with a place of its own on the stream, such as a fight, or something that is always there | A script that stays loaded |

## How a cue is shown

1. A feature asks for a cue, e.g. `cards.pack_opened`, and passes data such as the viewer's name and the cards.
2. The overlay service looks up `[cues.pack_opened]` in the cards feature's configuration to get the template file and the duration. A feature may also pass a duration of its own, e.g. one that depends on how many cards there are.
3. Every connected overlay page receives the cue, loads the template, fills in the data and shows it.
4. After `duration_ms` the cue is removed.

Several cues at the same time stack vertically, centered at the bottom of the screen, newest at the bottom. If no overlay page is connected, the cue is dropped and a warning is logged.

## URL options

| URL | Effect |
|-----|--------|
| `http://127.0.0.1:8090/` | Normal mode: transparent background, for OBS |
| `http://127.0.0.1:8090/o/<feature>/<overlay>` | A [feature overlay](#feature-overlays); `?debug` works there too |
| `http://127.0.0.1:8090/?debug` | Checkerboard background, and a red "Disconnected" badge while the connection is down. For testing in a normal browser |

The page reconnects automatically every second after losing the connection, e.g. when the system restarts.

## Templates

A template is an HTML fragment. It can contain a `<style>` block, so a cue brings its own look and animations. Placeholders in double curly braces are replaced with the cue's data:

```html
<style>
  .my-cue { font: 600 28px system-ui; color: white; animation: pop-in 400ms both; }
  @keyframes pop-in { from { transform: scale(.5); opacity: 0; } }
</style>
<div class="my-cue">
  <img src="{{ $assets }}/images/pack.svg" alt="">
  {{ viewer }} opened the {{ pack }}!
</div>
```

| Placeholder | Value |
|-------------|-------|
| `{{ name }}` | The data value `name` that the feature passed. Each feature's README lists its cues' data |
| `{{ a.b }}` | Nested values, if a feature passes structured data |
| `{{ $assets }}` | URL of the feature's asset folder, for images, sounds and fonts: `{{ $assets }}/images/pack.svg` |
| `{{#each list}}` … `{{/each}}` | Repeats what's between them for every entry of the list `list`, e.g. one card per entry. Inside, the entry's fields are placeholders (`{{ name }}`), plus `{{ $item }}` (the entry itself), `{{ $index }}` (0, 1, …) and `{{ $number }}` (1, 2, …). Everything from outside stays available. Blocks can be nested |
| `{{> path }}` | Includes another template file from the same feature's assets. The path is relative to the feature's asset folder (the same root as `{{ $assets }}`), e.g. `{{> cues/card-style.html }}`. The included file is rendered with the same data and can use placeholders, `{{#each}}` and further includes. A `{field}` in the path is replaced by that data value, e.g. `{{> cues/card-details/{kind}.html }}` includes one file per kind; such a value may only contain letters, digits, `_` and `-` (otherwise nothing is included). Overrides apply to included files too |

A list of cards:

```html
<div class="my-cards">
  {{#each cards}}
  <div class="my-card" style="--i: {{ $index }}">{{ $number }}. {{ name }} ({{ rarity }})</div>
  {{/each}}
</div>
```

`{{ $index }}` in a CSS variable is handy for staggered animations: `animation-delay: calc(var(--i) * 150ms)`.

Rules:

- Values are **HTML-escaped**: a viewer named `<b>x</b>` shows up literally, it can't inject markup.
- Unknown placeholders become empty text.
- HTML comments (`<!-- ... -->`) are removed before rendering, so a template can document its placeholders in a comment.
- `<script>` tags in templates do **not** run. Use CSS animations, or a [live cue](#live-cues) for something that keeps changing.
- Class names apply to the whole page, so prefix them per cue (`.cards-opened …`) to avoid clashes between cues.
- Take colours and fonts from the [theme](#theme) (`var(--tg-panel)`, …) instead of writing your own, so every cue looks alike and a theme changes them all.
- A larger cue can keep its markup and its look apart: the markup file includes a style file, e.g. `pack_opened.html` starts with `{{> cues/pack_opened-style.html }}`. Keep placeholders out of the style file; pass data it needs as CSS variables on the cue's root element (`<div class="my-cue" style="--end: {{ end_ms }}ms">`). Each file can then be overridden on its own.
- Make the animation end before `duration_ms` (e.g. a fade-out starting at `duration_ms − 400`). Otherwise the cue disappears abruptly.

## Live cues

A live cue is for something that changes while it is on screen and whose end isn't known yet. A feature starts it, changes it as often as it likes, and ends it. A page that is opened or reloaded meanwhile shows the current state.

It is drawn by a **script** instead of a template, set in the feature's configuration as [`[live_cues.<name>]`](configuration.md#live_cueslive-cue). The script is a JavaScript module that exports `start`:

```js
export function start({ element, state, assets, clock }) {
  const draw = (state) => { element.textContent = `Health: ${state.health}`; };
  draw(state);
  return {
    update(state, events) { draw(state); },
    end(state) { return new Promise((resolve) => setTimeout(resolve, 1000)); },
  };
}
```

| Name | What |
|------|------|
| `element` | An empty element on the stage, in the same stack as the other cues. Everything the script shows goes in here |
| `state` | Everything the feature says about the cue now. Its README describes it |
| `assets` | URL of the feature's asset folder, like `{{ $assets }}` in templates |
| `clock` | The [time](#the-clock) the cue is at |
| `update(state, events)` | Called after every change with the whole new state, and with what just happened (e.g. a hit). A reloaded page gets the state but not what happened before |
| `end(state)` | Called at the end. The element is removed when the promise it returns is done, at the latest after 15 seconds |

`update` and `end` are optional. The calls come one after another, in the right order, also while the script still loads.

- Scripts can import the shared kit, e.g. Preact: `import { html, render } from "/static/common/kit.js";`. Put text from viewers on the page with that or with `textContent`, never with `innerHTML`: it isn't escaped for you.
- The [theme](#theme) and its building blocks work like in templates. For a full-screen cue, give your own box `position: absolute; inset: 0`.
- A script that fails doesn't affect other cues; the error is in the browser's console.
- If the page loses its connection for more than 5 seconds, it removes all live cues. They come back with the connection.
- Scripts are only loaded from the feature itself or your [override folder](#overriding-assets), never from folders with files of other people, such as imported card collections. A changed script is used the next time the cue starts, or after reloading the page.

### The clock

A cue that goes along with time gets it from the server, which can pause it. The page stays `buffer_ms` behind, so whatever happens has arrived before it has to be shown.

| Name | What |
|------|------|
| `clock.time` | What to show now, in seconds. Stands still while paused, never goes back |
| `clock.watch(run)` | Calls `run(time)` for every frame, for smooth movement. Returns a function that stops it |
| `clock.at(time, run)` | Calls `run()` when `clock.time` gets there, e.g. to show a hit at the right moment |

### Trying it: the countdown

The overlay has a small live cue of its own that needs no feature. In the console of [`tgame dev`](cli.md#tgame-dev), type `countdown 60`, then `countdown pause`, `countdown continue` and `countdown end`; reload the overlay page in between. Its script, `services/overlay/src/tg_overlay/assets/cues/countdown.js`, is a good start for your own; `assets/overlay/cues/countdown.js` replaces it.

## Feature overlays

A feature can have overlays of its own. Each is a page, `http://127.0.0.1:8090/o/<feature>/<overlay>`, that you add to OBS as a Browser Source like the general overlay, so you decide where it is, how big it is and in which scenes. The [guided setup](manager.md#guided-setup) adds each with one click, and the manager's dashboard lists them all and shows which are open.

They are set in the feature's configuration as [`[overlays.<name>]`](configuration.md#overlaysoverlay). What a feature doesn't show in an overlay of its own, it shows as cues in the general one.

### Stages

Two features may want to show something big at the same time: a duel while a boss fight runs. That is what **stages** are for. Every feature overlay belongs to a stage, and on a stage there is one show at a time; the next one waits until it is over, in the order they came.

- All overlays are on the stage `main` unless you change it, so nothing ever overlaps.
- If two overlays have different places on your stream, give one a stage of its own: `stage = "corner"` in its `[overlays.<name>]`. Both can then show something at the same time.
- The manager's [dashboard](manager.md#stages-and-overlays) shows what is on each stage and what waits, and can cancel what is running.
- Cues and live cues in the general overlay have no stage. They are shown right away.
- If something starts while no page of its overlay is open, there is a warning in the log. It goes on all the same.

### Scripts of feature overlays

A feature overlay is drawn by a JavaScript module that exports `start`. Other than a live cue's, it is started once, when the page opens, and stays:

```js
export function start({ element, state, assets, clock }) {
  const update = (state, events = []) => {
    element.textContent = state.health === undefined ? "" : `Health: ${state.health}`;
  };
  update(state);
  return { update, stage(taken) { element.style.opacity = taken ? 0.3 : 1; } };
}
```

| Name | What |
|------|------|
| `element` | The page: an empty element as big as the Browser Source |
| `state` | What the feature shows now. `{}`: nothing |
| `assets` | URL of the feature's asset folder |
| `clock` | The [time](#the-clock) of what is shown. It begins anew with everything new the feature shows, and what was planned with `clock.at` before is forgotten |
| `update(state, events)` | Called after every change with the whole new state, and with what just happened. For `{}`, remove everything, e.g. by fading it out |
| `stage(taken)` | Called when another overlay on the same stage begins to show something (`true`) and when the stage is free again (`false`), so that something that is always there can make room |

`update` and `stage` are optional. What is said about scripts of [live cues](#live-cues) is true here too: the shared kit, text from viewers, where scripts may come from, and that everything is removed when the connection is lost for more than 5 seconds. A changed script needs a reload of the page. If a script fails to start, the page tries again with the next change.

### Building blocks for scripts

`/static/common/overlay.js` has what most of these scripts need. Each part works without the others:

```js
import { Effects, fadeOut, fitScreen, preload } from "/static/common/overlay.js";
```

| Name | What |
|------|------|
| `fitScreen(element, { width, height })` | A box of a fixed size (1920 × 1080 if omitted) that is scaled to fill the page and centered in it. Draw into the box it returns, in its pixels, whatever the size of the source in OBS |
| `await preload(urls)` | Loads images before they are needed, so none pops up late. A missing one is only reported in the browser's console |
| `await fadeOut(element, ms)` | Fades an element out and removes it |
| `new Effects(layer, { clock, lateAfter })` | Short-lived elements on `layer`, a positioned element on top of the others. With `clock`, an effect whose time `at` was more than `lateAfter` seconds ago (1 if omitted) is skipped, so nobody sees a burst of old hits after OBS had hidden the page |
| `effects.place(element)` | Where an element is on the layer: `x` and `y` of its middle, `width`, `height` |
| `effects.play(name, frames, { at, text, duration, easing })` | An element with the CSS class `name`, animated with `frames` (as in [`Element.animate`](https://developer.mozilla.org/docs/Web/API/Element/animate)) and then removed. Returns the element, or `null` if it was too late |
| `effects.fly(name, from, to, options)` | From one place to another, turned into the direction of flight, e.g. a shot |
| `effects.float(name, place, { rise, … })` | Rises and fades, e.g. a number over somebody who was hit |
| `effects.clear()` | Removes all effects |

### Trying it: the demo

The overlay has a feature overlay of its own that needs no feature. Open `http://127.0.0.1:8090/o/overlay/demo?debug`, and type `demo 60` and `demo 20` in the console of [`tgame dev`](cli.md#tgame-dev): the second countdown waits for the first. `demo pause`, `demo continue` and `demo end` control the one that is shown; the dashboard shows both on the stage and can cancel the running one. Its script, `services/overlay/src/tg_overlay/assets/overlays/demo.js`, is a good start for your own; `assets/overlay/overlays/demo.js` replaces it.

## Theme

All cues share one look, set by CSS variables in the shared theme `/static/common/theme.css` (in `tg_runtime/kit/`). The [player page](player-page.md) uses the same file, so the overlay and the page match unless a [theme](player-page.md#themes) is chosen there.

| Variable | Used for |
|----------|----------|
| `--tg-bg` | Page background (player page) |
| `--tg-panel`, `--tg-panel-2` | Boxes and cards; headers and insets inside them |
| `--tg-border` | Borders |
| `--tg-text`, `--tg-muted` | Text; secondary text |
| `--tg-accent`, `--tg-accent-text` | Names and highlights; text on the accent colour |
| `--tg-gold` | Rewards, wins, emphasis |
| `--tg-error`, `--tg-success` | Damage and errors; health and success |
| `--tg-track` | The empty part of a bar |
| `--tg-radius`, `--tg-shadow`, `--tg-font` | Corner radius, box shadow, font family |
| `--tg-bg-image`, `--tg-image-bg`, `--tg-backdrop`, `--tg-color-scheme` | Player page only: pattern on the background; colour behind pictures (light in a dark theme, so dark drawings stay visible); colour over the page behind a dialog; `light` or `dark` scrollbars and form controls |

The overlay page also has a few shared building blocks (in `/static/common/cues.css`) any template can use:

| Name | What |
|------|------|
| `.tg-panel` | A box in the theme's look: panel background, border, radius, shadow, text colour and font |
| `tg-pop-in` | Keyframes: rise and grow in, e.g. `animation: tg-pop-in 400ms var(--tg-ease-pop) both` (`--tg-ease-pop` overshoots a little) |
| `tg-show`, `tg-fade-out` | Keyframes: fade in; fade out (use with `forwards` at the end of a cue) |

To give the stream a different look, write a stylesheet that sets the variables and point `theme_css` in [`overlay.toml`](configuration.md#overlaytoml) at it:

```css
/* assets/theme.css */
:root {
  --tg-panel: #1f1a2e;
  --tg-panel-2: #2a2340;
  --tg-text: #f6f0ff;
  --tg-border: #6c5a9c;
}
```

It loads after the shared theme and the building blocks, so it can override any of them. After editing it, reload the Browser Source (the overlay page reads it when it loads; templates are read on every cue).

## Assets

Each feature ships its templates and media in its package's `assets/` folder. They are served at:

```
http://127.0.0.1:8090/assets/<feature>/<path>
```

For example, `/assets/cards/images/pack.svg`. Files are sent with caching disabled, so changes show up on the next cue.

### Overriding assets

To customize a template or image **without editing the feature**, put a file with the same relative path into the override folder (`assets/` in the project folder by default, configurable as `assets_override_dir` in [`overlay.toml`](configuration.md#overlaytoml) and [`web.toml`](configuration.md#webtoml)):

```
assets/<feature>/<path>   is used instead of   the feature's assets/<path>
```

Both the overlay and the player page serve the override (the player page uses the same files for card images). A feature may also serve folders with files of its own from the data folder, like the images of the cards feature's [collections](../../features/cards/docs/collections.md#collections); an override wins there too.

Example, a custom pack-opening cue:

1. Copy `features/cards/src/tg_feature_cards/assets/cues/pack_opened.html`
2. to `assets/cards/cues/pack_opened.html`
3. and edit the copy.

For duels you don't have to write one: the [combat lab](../../features/cards/docs/cues.md#combat-lab) makes it.

The next cue uses your version. No restart is needed, and the change survives updates of the feature. Delete your copy to go back to the original.

You can also point a cue at a different file instead: set `template = "cues/my_version.html"` under `[cues.pack_opened]` in `config/features/cards.toml`, and place the file at `assets/cards/cues/my_version.html`. This one needs a restart, because it is a config change.

Paths that try to leave the asset folders (`../`) are refused.
