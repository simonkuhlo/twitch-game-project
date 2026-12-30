// The combat lab's page: the choices, and the buttons that play, pause and seek. What there is to
// show comes from the server; stage.js draws it like the overlay does.

import { api } from "/static/common/api.js";

const lab = await api("GET", "/api/lab");
const { replay: gameReplay, standard } = lab;
const gameLook = gameReplay.look;
const own = "As the game does"; // the view the game uses for this kind of fight

const TABS = [["show", "Presentation"], ["parts", "Components"], ["effects", "Effects"]];

// Options without a tab are always visible, above the tabs. Those with `look` are settings of the
// duel view, those with `setting` are settings of the replay; the others are only for the lab.
const OPTIONS = [
  { key: "fight", label: "Fight", start: "0", choices: lab.fights.map(({ name }, i) => [String(i), name]) },
  { key: "view", label: "View", start: "", choices: [["", own], ...lab.views.map((name) => [name, name])] },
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

const times = (value) => `${value.toFixed(2)}x`;
const seconds = (value) => `${value.toFixed(1)} s`;
const SLIDERS = {
  speed: { min: 0.1, max: 2, step: 0.05, start: 1, text: times },
  scale: { tab: "show", look: true, label: "Scale", min: 0.5, max: 1.5, step: 0.05, text: times },
  gap: { tab: "show", look: true, label: "Gap between the sides", min: 0.5, max: 2, step: 0.05, text: times },
  pace: { tab: "show", setting: "speed", label: "Fight speed", min: 0.1, max: 3, step: 0.05, start: gameReplay.speed, text: times },
  opening: { tab: "effects", setting: "intro_ms", label: "Time for the start", min: 0, max: 5, step: 0.1, start: gameReplay.intro_ms / 1000, text: seconds },
  ending: { tab: "effects", setting: "outro_ms", label: "Time for the end", min: 0, max: 10, step: 0.1, start: gameReplay.outro_ms / 1000, text: seconds },
  card_ms: { tab: "parts", look: true, label: "How long a card flashes", min: 100, max: 3000, step: 100, text: (value) => seconds(value / 1000) },
  limit: { tab: "parts", setting: "busy_below_ms", label: "Stay filled when refilling faster than", min: 0, max: 1.5, step: 0.05, start: gameReplay.busy_below_ms / 1000, text: (value) => (value ? `${value.toFixed(2)} s` : "Never") },
};

const byId = (id) => document.getElementById(id);
const [viewport, frame, form, seek, time, playButton, caption, message] =
  ["viewport", "stage", "options", "seek", "time", "play", "caption", "message"].map(byId);
if (frame.contentDocument?.readyState !== "complete" || frame.contentDocument.URL === "about:blank") {
  await new Promise((resolve) => frame.addEventListener("load", resolve, { once: true }));
}
const page = frame.contentDocument;
// Loaded in there, so that everything it draws belongs to that page.
const { Player } = await frame.contentWindow.eval('import("/lab/stage.js")');
const player = new Player();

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

const fightKind = () => lab.fights[Number(chosen.fight)].kind;
const currentView = () => chosen.view || lab.used_views[fightKind()];

// The game's settings with what is chosen here.
const currentReplay = () => ({
  ...gameReplay,
  speed: Number(chosen.pace),
  intro_ms: Math.round(chosen.opening * 1000),
  outro_ms: Math.round(chosen.ending * 1000),
  usual_rate: chosen.usual,
  busy_below_ms: Math.round(chosen.limit * 1000),
  look: currentLook(),
});

// --- The fight on the stage

let captions = [];
let fightEnd = 0; // when the result comes
let shown = ""; // what the server was asked for last
let latest = 0; // the newest refresh; older ones that finish later are ignored

const showPlaying = () => { playButton.textContent = player.playing ? "Pause" : "Play"; };

function seekTo(time) {
  showPlaying();
  player.seek(time).catch((error) => say(error.message, true));
}

async function refresh(position = () => player.time) {
  const id = ++latest;
  page.body.dataset.background = chosen.background;
  const isDuel = currentView() === "duel";
  for (const { key, look } of OPTIONS) if (look) form.querySelector(`[data-key="${key}"]`).disabled = !isDuel;
  for (const [key, { look }] of Object.entries(SLIDERS)) if (look) byId(key).disabled = !isDuel;
  if (chosen.layout !== "corner") form.querySelector('[data-key="corner"]').disabled = true;
  if (chosen.activation === "cards") form.querySelector('[data-key="weapon_progress"]').disabled = true;
  if (chosen.activation === "loadout") byId("card_ms").disabled = true;
  form.querySelector('[data-key="usual"]').disabled = !isDuel || chosen.action_rate === "off";
  const wanted = { fight: Number(chosen.fight), view: currentView(), replay: currentReplay() };
  if (JSON.stringify(wanted) === shown) return;
  try {
    const replay = await api("POST", "/api/replay", wanted);
    if (id !== latest) return;
    shown = JSON.stringify(wanted);
    captions = replay.captions;
    seek.max = replay.end * 1000;
    fightEnd = replay.over;
    await player.load(replay, position());
    showPlaying();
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

// The settings that count for every view come last in a tab.
const settings = {};
for (const tab of Object.keys(panels)) {
  settings[tab] = document.createElement("div");
  settings[tab].className = "settings";
  settings[tab].innerHTML = "<p>For every view of a duel:</p>";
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
  row.title = slider.look ? "Double-click for the standard" : "Double-click for the saved setting";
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
  const from = { fight: () => 0, intro: () => 0, result: () => fightEnd - 0.3 }[target.name];
  if (from) player.set({ playing: true });
  refresh(from);
});
for (const [key, { min, max, step, look, start }] of Object.entries(SLIDERS)) {
  const slider = byId(key);
  Object.assign(slider, { min, max, step });
  const set = (value) => {
    chosen[key] = String(value);
    showChoices();
    remember();
    if (key === "speed") player.set({ rate: Number(value) });
    else refresh();
  };
  slider.addEventListener("input", () => set(slider.value));
  slider.addEventListener("dblclick", () => set(look ? standard.look[key] : start));
}
showChoices();

const toggle = () => {
  const again = player.over;
  player.set({ playing: again || !player.playing });
  if (again) seekTo(0);
  showPlaying();
};
const restart = () => {
  player.set({ playing: true });
  seekTo(0);
};
playButton.addEventListener("click", toggle);
byId("restart").addEventListener("click", restart);
seek.addEventListener("input", () => {
  player.set({ playing: false });
  seekTo(seek.value / 1000);
});
document.addEventListener("keydown", (event) => {
  if (event.target.id in SLIDERS && event.key.startsWith("Arrow")) return; // they move the slider
  const step = { ArrowLeft: -0.1, ArrowRight: 0.1 }[event.key];
  if (event.key === " ") toggle();
  else if (event.key === "r" && !event.ctrlKey && !event.metaKey) restart();
  else if (step) {
    player.set({ playing: false });
    seekTo(player.time + step);
  } else return;
  event.preventDefault();
});

// --- Saving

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
byId("use").addEventListener("click", attempt(async () => {
  const kind = fightKind();
  const { path, ignored } = await api("PUT", "/api/settings", { kind, view: currentView(), replay: currentReplay() });
  lab.used_views[kind] = currentView();
  if (ignored) throw new Error(`Saved in ${path}, but something else sets it too, e.g. cards.local.toml or an environment variable.`);
  say(`Saved in ${path}. The game uses it after a restart of the system.`);
}));
byId("standard").addEventListener("click", attempt(async () => {
  for (const [key, value] of Object.entries(standard.look)) chosen[key] = String(value);
  showChoices();
  remember();
  await refresh();
}));
if (lab.old_look) say(`${lab.old_look} isn't used any more: looks are settings now. Choose it here, press Use in game, and delete the file.`, true);

// --- The page

function fit() {
  frame.style.transform = `scale(${Math.min(viewport.clientWidth / 1920, viewport.clientHeight / 1080)})`;
}
new ResizeObserver(fit).observe(viewport);

function tick() {
  player.tick();
  const now = player.time;
  if (player.over && player.playing) {
    player.set({ playing: false });
    showPlaying();
  }
  if (document.activeElement !== seek || player.playing) seek.value = now * 1000;
  time.textContent = `${now.toFixed(1)} / ${(seek.max / 1000).toFixed(1)} s`;
  const text = captions.find(({ since, until }) => since <= now && now < until)?.text ?? "";
  caption.hidden = !text;
  if (caption.textContent !== text) caption.textContent = text;
  requestAnimationFrame(tick);
}

player.set({ rate: Number(chosen.speed) });
await refresh(() => 0);
tick();
