// The manager page: state and buttons, the live event log, and the settings editor.
// Everything arrives over one WebSocket (/ws); actions are plain HTTP calls to /api/*.

"use strict";

const { h } = SchemaForm;
const $ = (selector) => document.querySelector(selector);
const MAX_ENTRIES = 1000;
const LEVELS = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };

let state = null;

// --- HTTP -------------------------------------------------------------------

async function api(method, url, body) {
  const response = await fetch(url, {
    method,
    // The custom header proves the request comes from this page (see web.py).
    headers: { "X-Tgame": "1", ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(data.message || data.detail || response.statusText);
    error.status = response.status;
    error.data = data;
    throw error;
  }
  return data;
}

// Disable the clicked button while the request runs; show failures as a banner.
async function act(button, method, url) {
  button.disabled = true;
  try {
    renderState(await api(method, url));
  } catch (error) {
    flash(`${url}: ${error.message}`);
  } finally {
    button.disabled = false;
    if (state) renderState(state);
  }
}

let flashed = null;
function flash(text) {
  flashed = text;
  if (state) renderState(state);
  setTimeout(() => { if (flashed === text) { flashed = null; renderState(state); } }, 8000);
}

// --- WebSocket ----------------------------------------------------------------

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.onopen = () => $("#connection").classList.add("up");
  socket.onclose = () => {
    $("#connection").classList.remove("up");
    setTimeout(connect, 1500); // the manager may be restarting
  };
  socket.onmessage = (message) => {
    const update = JSON.parse(message.data);
    switch (update.type) {
      case "history":
        $("#events").replaceChildren();
        $("#log").replaceChildren();
        update.entries.forEach(addEntry);
        break;
      case "state": renderState(update); break;
      default: addEntry(update);
    }
  };
}

// --- state: header, banners, services, scenario ----------------------------------

function systemStatus(s) {
  if (!s.system.built) return s.system.config_error ? ["config error", "error"] : ["not built", ""];
  const states = s.services.map((x) => x.state);
  if (states.length && states.every((x) => x === "running")) return ["running", "running"];
  if (states.some((x) => x === "stopping")) return ["stopping", "stopping"];
  if (states.some((x) => x === "failed")) return ["failed", "failed"];
  if (states.some((x) => x === "running")) return ["partly running", "partial"];
  return ["stopped", ""];
}

function renderState(s) {
  state = s;
  const [label, css] = systemStatus(s);
  const status = $("#system-status");
  status.textContent = label;
  status.className = `pill ${css}`;
  const running = s.services.some((x) => x.state === "running");
  $("#system-start").disabled = s.services.length > 0 && s.services.every((x) => x.state === "running");
  $("#system-stop").disabled = !running;

  const banners = [];
  for (const prompt of s.prompts) {
    banners.push(h("div", { class: "banner prompt" },
      h("span", { class: "grow" }, prompt.text),
      prompt.url ? h("a", { href: prompt.url, target: "_blank", rel: "noopener" }, "Open") : null));
  }
  if (s.system.config_error) {
    banners.push(h("div", { class: "banner error" },
      h("div", { class: "grow" }, h("strong", {}, "The configuration is invalid. "),
        "Fix it in Settings (or the files), then press Start.",
        h("pre", {}, s.system.config_error))));
  }
  if (s.system.config_changed) {
    banners.push(h("div", { class: "banner notice" },
      h("span", { class: "grow" }, "Settings were saved. Restart the system to apply them."),
      h("button", { class: "primary", onclick: (e) => act(e.target, "POST", "/api/system/restart") },
        "Restart now")));
  }
  if (flashed) banners.push(h("div", { class: "banner error" }, flashed));
  $("#banners").replaceChildren(...banners);

  $("#no-services").hidden = s.services.length > 0;
  $("#services tbody").replaceChildren(...s.services.map((service) => {
    const active = service.state === "running" || service.state === "stopping";
    const action = active ? "stop" : "start";
    return h("tr", {},
      h("td", {}, h("strong", {}, service.name),
        service.error ? h("div", { class: "error" }, service.error) : null,
        ...service.connections.map(connectionLine)),
      h("td", {}, h("span", { class: `pill ${service.state}` }, service.state)),
      h("td", {}, h("button", {
        class: "small",
        disabled: service.state === "stopping",
        onclick: (e) => act(e.target, "POST", `/api/services/${encodeURIComponent(service.name)}/${action}`),
      }, active ? "Stop" : "Start")));
  }));

  const scenario = $("#scenario");
  if (!s.scenario) {
    scenario.className = "muted";
    scenario.textContent = running ? "unknown" : "system not running";
  } else {
    scenario.className = "";
    scenario.replaceChildren(
      h("strong", {}, s.scenario.name ?? "none"),
      h("div", { class: "chips" }, ...(s.scenario.actions.length
        ? s.scenario.actions.map((a) => h("span", { class: "chip" }, a))
        : [h("span", { class: "muted" }, "no actions available")])));
  }
}

function connectionLine(c) {
  const parts = [`${c.target}: ${c.state}`];
  if (c.detail) parts.push(`(${c.detail})`);
  if (c.retry_in_seconds != null) parts.push(`next attempt ${clock(Date.parse(c.created_at) / 1000 + c.retry_in_seconds)}`);
  return h("div", { class: `connection ${c.state}` }, parts.join(" "));
}

// --- events and log ---------------------------------------------------------------

function clock(time) {
  const date = typeof time === "number" ? new Date(time * 1000) : new Date(time);
  return date.toLocaleTimeString([], { hour12: false });
}

function addEntry(entry) {
  if (entry.type === "message") addMessage(entry);
  else if (entry.type === "log") addLog(entry);
}

function addMessage(entry) {
  const text = JSON.stringify(entry.data);
  const li = h("li", { "data-search": `${entry.name} ${text}`.toLowerCase() },
    h("details", {},
      h("summary", {},
        h("span", { class: "time" }, clock(entry.time)),
        h("span", { class: `kind ${entry.kind}` }, entry.kind),
        h("strong", {}, entry.name),
        h("span", { class: "summary" }, text === "{}" ? "" : text)),
      h("pre", {}, JSON.stringify(entry.data, null, 2))));
  li.hidden = !matchesFilter(li);
  prepend($("#events"), li, $("#events-pause").checked);
}

function addLog(entry) {
  const li = h("li", { class: entry.level, "data-level": LEVELS[entry.level] ?? 20 },
    h("span", { class: "time" }, clock(entry.time)),
    `${entry.level.padEnd(8)}`, h("span", { class: "logger" }, `${entry.logger}: `), entry.text,
    ...Object.entries(entry.fields ?? {}).map(([key, value]) =>
      h("span", { class: "log-field" }, ` ${key}=${value}`)));
  li.hidden = Number(li.dataset.level) < Number($("#log-level").value);
  prepend($("#log"), li, false);
}

const paused = [];
function prepend(list, li, hold) {
  if (hold) { paused.push(li); return; }
  list.prepend(li);
  while (list.children.length > MAX_ENTRIES) list.lastChild.remove();
}

function matchesFilter(li) {
  const filter = $("#events-filter").value.trim().toLowerCase();
  return !filter || li.dataset.search.includes(filter);
}

// --- settings -----------------------------------------------------------------------

let current = null; // { view, form }

async function loadSections() {
  const sections = await api("GET", "/api/config");
  $("#sections").replaceChildren(...sections.map((section) =>
    h("li", {}, h("button", { "data-key": section.key, onclick: () => openSection(section.key) },
      section.title))));
}

async function openSection(key) {
  for (const b of document.querySelectorAll("#sections button")) {
    b.classList.toggle("active", b.dataset.key === key);
  }
  try {
    showSection(await api("GET", `/api/config/${key}`));
  } catch (error) {
    $("#section").replaceChildren(h("p", { class: "result bad" }, error.message));
  }
}

function showSection(view, message) {
  const form = SchemaForm.build(view);
  current = { view, form };
  const result = h("span", { class: "result ok" }, message || "");
  const errors = h("ul", { class: "error-list" });
  const save = h("button", { class: "primary", onclick: () => saveSection(save, result, errors) }, "Save");
  $("#section").replaceChildren(h("div", {},
    h("div", { class: "section-head" },
      h("h3", {}, view.title),
      h("code", { class: "muted" }, view.file),
      h("span", { class: "muted" }, `Takes effect after a ${view.applies}.`)),
    view.error ? h("p", { class: "result bad" }, `The current configuration is invalid: ${view.error}`) : null,
    h("div", { class: "section-actions" }, save,
      h("button", { onclick: () => openSection(view.key) }, "Revert"), result),
    errors,
    form.el));
}

async function saveSection(button, result, errors) {
  const { view, form } = current;
  result.textContent = "";
  errors.replaceChildren();
  let value;
  try {
    value = form.get();
  } catch (error) {
    result.className = "result bad";
    result.textContent = error.message;
    return;
  }
  button.disabled = true;
  try {
    const saved = await api("PUT", `/api/config/${view.key}`, { value, version: view.version });
    const count = saved.changed.length;
    showSection(saved, count ? `Saved ${count} change${count > 1 ? "s" : ""}.` : "Nothing changed.");
  } catch (error) {
    result.className = "result bad";
    result.textContent = error.message;
    const list = error.data?.errors || [];
    errors.replaceChildren(...list.map((e) =>
      h("li", {}, h("code", {}, e.path.join(".") || "(section)"), `: ${e.message}`)));
    form.showErrors(list);
  } finally {
    button.disabled = false;
  }
}

// --- wiring -------------------------------------------------------------------

function showTab(name) {
  for (const b of document.querySelectorAll(".tabs button")) {
    b.classList.toggle("active", b.dataset.tab === name);
  }
  for (const tab of document.querySelectorAll(".tab")) tab.hidden = tab.id !== `tab-${name}`;
  if (name === "settings" && !$("#sections").children.length) loadSections();
}

document.addEventListener("DOMContentLoaded", () => {
  for (const b of document.querySelectorAll(".tabs button")) b.onclick = () => showTab(b.dataset.tab);
  for (const action of ["start", "stop", "restart"]) {
    const button = $(`#system-${action}`);
    button.onclick = () => act(button, "POST", `/api/system/${action}`);
  }
  $("#events-filter").oninput = () => {
    for (const li of $("#events").children) li.hidden = !matchesFilter(li);
  };
  $("#events-pause").onchange = (e) => {
    if (!e.target.checked) paused.splice(0).forEach((li) => prepend($("#events"), li, false));
  };
  $("#events-clear").onclick = () => $("#events").replaceChildren();
  $("#log-clear").onclick = () => $("#log").replaceChildren();
  $("#log-level").onchange = () => {
    for (const li of $("#log").children) li.hidden = Number(li.dataset.level) < Number($("#log-level").value);
  };
  connect();
});
