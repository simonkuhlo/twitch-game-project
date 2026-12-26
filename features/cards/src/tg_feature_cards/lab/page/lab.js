// The combat lab's page: the choices, and the clock that plays, pauses and seeks. The template
// and the replay's data come from the server; they are rendered like on the overlay.

import { api } from "/static/common/api.js";
import { renderTemplate } from "/static/common/template.js";

const lab = await api("GET", "/api/lab");
const { look: gameLook, replay: gameReplay } = lab;

const TABS = [["show", "Presentation"], ["parts", "Components"], ["effects", "Effects"]];

// Options without a tab are always visible, above the tabs. Those with `look` are part of the
// exported file; the others are only for the lab, or a setting of the game (`setting`).
const OPTIONS = [
  { key: "fight", label: "Fight", start: "0", choices: lab.fights.map((name, i) => [String(i), name]) },
  { tab: "show", look: true, key: "layout", label: "Layout", choices: [["compact", "Compact"], ["full", "Full screen"], ["corner", "Corner"]] },
  { tab: "show", look: true, key: "corner", label: "Which corner", choices: [["bottom-right", "Bottom right"], ["bottom-left", "Bottom left"], ["top-right", "Top right"], ["top-left", "Top left"]] },
  { tab: "show", key: "background", label: "Background", start: "dark", choices: [["dark", "Dark"], ["bright", "Bright"], ["busy", "Busy"]] },
  { tab: "parts", look: true, key: "activation", label: "Card activation", choices: [["cards", "Cards flash"], ["loadout", "Loadout row"], ["mixed", "Action card row, others flash"]] },
  { tab: "parts", look: true, key: "action_rate", label: "Action rate", choices: [["around", "Around portrait"], ["badge", "Badge"], ["off", "Off"]] },
  { tab: "parts", look: true, key: "weapon_progress", label: "Cycling and reloading", choices: [["ring", "Ring"], ["bar", "Bar"], ["off", "Off"]] },
  { tab: "parts", setting: "usual_rate", key: "usual", label: "Green and red compare with", start: gameReplay.usual_rate, choices: [["card", "Character card"], ["lasting", "Rate without temporary effects"]] },
  { tab: "effects", look: true, key: "shots", label: "Shots", choices: [["tracer", "Tracer"], ["trail", "Smoke trail"], ["muzzle", "Flash and impact"]] },
  { tab: "effects", look: true, key: "melee", label: "Melee", choices: [["slash", "Slash"], ["lunge", "Lunge and slash"], ["swing", "Swung weapon"]] },
  { tab: "effects", look: true, key: "intro", label: "Start of the fight", choices: [["fade", "Fade in"], ["entrance", "Entrance"], ["versus", "Face-off"]] },
  { tab: "effects", look: true, key: "result", label: "End of the fight", choices: [["banner", "Banner"], ["spotlight", "Winner steps forward"], ["stamp", "Stamp"]] },
];

// `cards` and `limit` are seconds the viewer sees, also in slow motion.
const times = (value) => `${value.toFixed(2)}x`;
const seconds = (value) => `${value.toFixed(1)} s`;
const SLIDERS = {
  speed: { min: 0.1, max: 2, step: 0.05, start: 1, text: times },
  scale: { tab: "show", look: true, label: "Scale", min: 0.5, max: 1.5, step: 0.05, text: times },
  gap: { tab: "show", look: true, label: "Gap between the sides", min: 0.5, max: 2, step: 0.05, text: times },
  pace: { tab: "show", setting: "speed", label: "Fight speed", min: 0.1, max: 3, step: 0.05, start: gameReplay.speed, text: times },
  opening: { tab: "effects", setting: "intro_ms", label: "Time for the start", min: 0, max: 5, step: 0.1, start: gameReplay.intro_ms / 1000, text: seconds },
  ending: { tab: "effects", setting: "outro_ms", label: "Time for the end", min: 0, max: 10, step: 0.1, start: gameReplay.outro_ms / 1000, text: seconds },
  cards: { tab: "parts", setting: "card_ms", label: "How long a card flashes", min: 0.1, max: 3, step: 0.1, start: gameReplay.card_ms / 1000, text: seconds },
  limit: { tab: "parts", setting: "busy_below_ms", label: "Stay filled when refilling faster than", min: 0, max: 1.5, step: 0.05, start: gameReplay.busy_below_ms / 1000, text: (value) => (value ? `${value.toFixed(2)} s` : "Never") },
};

const byId = (id) => document.getElementById(id);
const [viewport, frame, form, seek, time, playButton, caption, message] =
  ["viewport", "stage", "options", "seek", "time", "play", "caption", "message"].map(byId);
if (frame.contentDocument?.readyState !== "complete" || frame.contentDocument.URL === "about:blank") {
  await new Promise((resolve) => frame.addEventListener("load", resolve, { once: true }));
}
const page = frame.contentDocument;
const stage = page.getElementById("stage");

// --- What is chosen. It lives in the address, so a reload keeps it.

const controls = [...OPTIONS, ...Object.entries(SLIDERS).map(([key, slider]) => ({ key, ...slider }))];
const chosen = Object.fromEntries(controls.map(({ key, look, start }) => [key, String(look ? gameLook[key] : start)]));
for (const [key, value] of new URLSearchParams(location.hash.slice(1))) {
  if (OPTIONS.find((o) => o.key === key)?.choices.some(([choice]) => choice === value)) chosen[key] = value;
  const slider = SLIDERS[key];
  if (slider && value !== "" && value >= slider.min && value <= slider.max) chosen[key] = value;
}
const savedTab = new URLSearchParams(location.hash.slice(1)).get("tab");
chosen.tab = TABS.some(([tab]) => tab === savedTab) ? savedTab : TABS[0][0];
const remember = () => history.replaceState(null, "", `#${new URLSearchParams(chosen)}`);

const currentLook = () => Object.fromEntries(
  controls.filter(({ look }) => look).map(({ key }) => [key, SLIDERS[key] ? Number(chosen[key]) : chosen[key]]),
);

// --- The replay on the stage

let animations = [];
let clock = null; // an animation without effect that lasts as long as the replay
let captions = [];
let playing = true;
let shown = ""; // the HTML on the stage
let fightEnd = 0; // when the result comes
let latest = 0; // the newest refresh; older ones that finish later are ignored

function setTime(ms) {
  const position = Math.min(Math.max(ms, 0), Number(seek.max));
  const rate = Number(chosen.speed);
  for (const animation of animations) {
    animation.playbackRate = rate;
    if (playing) {
      // One shared start, so that hundreds of animations stay in step. play() wouldn't do that.
      animation.startTime = page.timeline.currentTime - position / rate;
    } else {
      animation.pause();
      animation.currentTime = position;
    }
  }
  playButton.textContent = playing ? "Pause" : "Play";
}

const answers = new Map(); // path -> what the server said
function get(path, params) {
  const url = `${path}?${new URLSearchParams(params)}`;
  if (!answers.has(url)) {
    const answer = api("GET", url);
    answers.set(url, answer);
    answer.catch(() => answers.delete(url));
  }
  return answers.get(url);
}

async function refresh(position = clock?.currentTime ?? 0) {
  const id = ++latest;
  const speed = Number(chosen.speed);
  page.body.dataset.background = chosen.background;
  form.querySelector('[data-key="corner"]').disabled = chosen.layout !== "corner";
  form.querySelector('[data-key="weapon_progress"]').disabled = chosen.activation === "cards";
  form.querySelector('[data-key="usual"]').disabled = chosen.action_rate === "off";
  byId("cards").disabled = chosen.activation === "loadout";
  try {
    const [template, replay] = await Promise.all([
      get("/api/template", currentLook()),
      get("/api/replay", {
        fight: chosen.fight,
        speed: chosen.pace,
        intro_ms: Math.round(chosen.opening * 1000),
        outro_ms: Math.round(chosen.ending * 1000),
        usual_rate: chosen.usual,
        busy_below_ms: Math.round(chosen.limit * 1000 * speed),
        card_ms: Math.max(Math.round(chosen.cards * 1000 * speed), 100),
      }),
    ]);
    const html = await renderTemplate(template.text, { ...replay.data, $assets: "/assets" });
    if (id !== latest) return;
    if (html !== shown) {
      shown = html;
      stage.innerHTML = `<div class="cue">${html}</div>`;
      captions = replay.captions;
      seek.max = replay.duration_ms;
      fightEnd = replay.data.end_ms;
      clock = stage.animate([], { duration: replay.duration_ms, fill: "both" });
    }
    // The gradient on busy progress moves at the same visible pace at every speed.
    const duel = stage.querySelector(".duel");
    duel.style.removeProperty("--duel-shimmer");
    const round = parseFloat(page.defaultView.getComputedStyle(duel).getPropertyValue("--duel-shimmer"));
    duel.style.setProperty("--duel-shimmer", `${round * speed}ms`);
    animations = [clock, ...page.getAnimations().filter((a) => a !== clock)];
    setTime(typeof position === "function" ? position() : position);
  } catch (error) {
    say(error.message, true);
  }
}

// --- The controls

const tabBar = document.createElement("div");
tabBar.className = "tabs";
const panels = {};
for (const [tab, label] of TABS) {
  const button = document.createElement("button");
  Object.assign(button, { type: "button", textContent: label });
  button.dataset.tab = tab;
  button.addEventListener("click", () => {
    chosen.tab = tab;
    remember();
    showTab();
  });
  tabBar.append(button);
  panels[tab] = document.createElement("div");
}
function showTab() {
  for (const button of tabBar.children) button.setAttribute("aria-pressed", button.dataset.tab === chosen.tab);
  for (const [tab, panel] of Object.entries(panels)) panel.hidden = tab !== chosen.tab;
}
form.append(tabBar, ...Object.values(panels));
showTab();

// The game's settings come last in a tab, below a note that they aren't in the exported file.
const settings = {};
for (const tab of Object.keys(panels)) {
  settings[tab] = document.createElement("div");
  settings[tab].className = "settings";
  settings[tab].innerHTML = "<p>Settings of the game, not part of the look. Save them on the Simulators page.</p>";
}
const place = ({ tab, setting }) => (setting ? settings : panels)[tab];

for (const option of OPTIONS) {
  const group = document.createElement("fieldset");
  group.dataset.key = option.key;
  group.innerHTML = `<legend>${option.label}</legend><div class="choices"></div>`;
  for (const [value, text] of option.choices) {
    const label = document.createElement("label");
    label.innerHTML = `<input type="radio" name="${option.key}" value="${value}"><span></span>`;
    label.querySelector("span").textContent = text;
    group.querySelector(".choices").append(label);
  }
  if (option.tab) place(option).append(group);
  else tabBar.before(group);
}
for (const [key, slider] of Object.entries(SLIDERS)) {
  if (!slider.tab) continue;
  const row = document.createElement("label");
  row.className = "slider";
  row.title = slider.look ? "Double-click for the standard" : "Double-click for the game's setting";
  row.innerHTML = `<span>${slider.label}</span><input id="${key}" type="range"><output id="${key}-value"></output>`;
  place(slider).append(row);
}
for (const [tab, box] of Object.entries(settings)) panels[tab].append(box);

function showChoices() {
  for (const { key } of OPTIONS) form.querySelector(`input[name="${key}"][value="${chosen[key]}"]`).checked = true;
  for (const [key, { text }] of Object.entries(SLIDERS)) {
    byId(key).value = chosen[key];
    byId(`${key}-value`).textContent = text(Number(chosen[key]));
  }
}

form.addEventListener("change", ({ target }) => {
  if (!(target.name in chosen)) return; // sliders have their own listeners
  chosen[target.name] = target.value;
  remember();
  // Show what was chosen: a new fight and how one starts from the beginning, the end at the end.
  const from = { fight: 0, intro: 0, result: () => fightEnd - 300 }[target.name];
  if (from !== undefined) playing = true;
  refresh(from);
});
for (const [key, { min, max, step, look, start }] of Object.entries(SLIDERS)) {
  const slider = byId(key);
  Object.assign(slider, { min, max, step });
  const set = (value) => {
    chosen[key] = String(value);
    showChoices();
    remember();
    if (key === "speed" && clock) setTime(clock.currentTime); // at once, the rest follows
    refresh();
  };
  slider.addEventListener("input", () => set(slider.value));
  slider.addEventListener("dblclick", () => set(look ? 1 : start));
}
showChoices();

const toggle = () => {
  const over = clock.currentTime >= Number(seek.max);
  playing = over || !playing;
  setTime(over ? 0 : clock.currentTime);
};
const restart = () => {
  playing = true;
  setTime(0);
};
playButton.addEventListener("click", toggle);
byId("restart").addEventListener("click", restart);
seek.addEventListener("input", () => {
  playing = false;
  setTime(Number(seek.value));
});
document.addEventListener("keydown", (event) => {
  if (!clock || (event.target.id in SLIDERS && event.key.startsWith("Arrow"))) return; // they move the slider
  const step = { ArrowLeft: -100, ArrowRight: 100 }[event.key];
  if (event.key === " ") toggle();
  else if (event.key === "r" && !event.ctrlKey && !event.metaKey) restart();
  else if (step) {
    playing = false;
    setTime(clock.currentTime + step);
  } else return;
  event.preventDefault();
});

// --- Exported looks

function say(text, error = false) {
  message.textContent = text;
  message.classList.toggle("error", error);
}
const attempt = (action) => async () => {
  say("");
  try {
    await action();
  } catch (error) {
    say(error.message, true);
  }
};
function choose(look) {
  for (const [key, value] of Object.entries(look)) chosen[key] = String(value);
  showChoices();
  remember();
  refresh();
}

byId("use").addEventListener("click", attempt(async () => {
  let saved;
  try {
    saved = await api("PUT", "/api/look", currentLook());
  } catch (error) {
    if (error.status !== 409 || !confirm(error.message)) throw error;
    saved = await api("PUT", "/api/look?replace=true", currentLook());
  }
  say(`Saved as ${saved.path}. The next duel uses it.`);
}));
byId("download").addEventListener("click", attempt(async () => {
  const { text } = await api("GET", `/api/template?${new URLSearchParams(currentLook())}`);
  const link = document.createElement("a");
  link.href = URL.createObjectURL(new Blob([text], { type: "text/html" }));
  link.download = "duel.html";
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  say(`Put it at ${lab.target} to use it.`);
}));
byId("open").addEventListener("click", () => byId("file").click());
byId("file").addEventListener("change", attempt(async () => {
  const [file] = byId("file").files;
  if (!file) return;
  const text = await file.text();
  byId("file").value = ""; // so the same file can be opened again
  choose(await api("POST", "/api/open", { text }));
  say(`Opened ${file.name}.`);
}));
byId("standard").addEventListener("click", attempt(async () => {
  choose(await api("POST", "/api/open", await api("GET", "/api/template")));
}));

// --- The page

function fit() {
  frame.style.transform = `scale(${Math.min(viewport.clientWidth / 1920, viewport.clientHeight / 1080)})`;
}
new ResizeObserver(fit).observe(viewport);

function tick() {
  const now = clock.currentTime;
  if (clock.playState === "finished" && playing) {
    playing = false;
    playButton.textContent = "Play";
  }
  if (document.activeElement !== seek || playing) seek.value = now;
  time.textContent = `${(now / 1000).toFixed(1)} / ${(seek.max / 1000).toFixed(1)} s`;
  const text = captions.find(({ at_ms, until_ms }) => at_ms <= now && now < until_ms)?.text ?? "";
  caption.hidden = !text;
  if (caption.textContent !== text) caption.textContent = text;
  requestAnimationFrame(tick);
}

await refresh(0);
if (clock) tick();
