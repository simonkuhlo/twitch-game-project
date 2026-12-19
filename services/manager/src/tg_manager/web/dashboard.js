// The dashboard (/): services, scenario, the live event log and the log lines.

"use strict";

const MAX_ENTRIES = 1000;
const LEVELS = { DEBUG: 10, INFO: 20, WARNING: 30, ERROR: 40, CRITICAL: 50 };

// --- services and scenario ----------------------------------------------------------

page.state = (s) => {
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
    scenario.textContent = s.services.some((x) => x.state === "running") ? "unknown" : "system not running";
  } else {
    scenario.className = "";
    scenario.replaceChildren(
      h("strong", {}, s.scenario.name ?? "none"),
      h("div", { class: "chips" }, ...(s.scenario.actions.length
        ? s.scenario.actions.map((a) => h("span", { class: "chip" }, a))
        : [h("span", { class: "muted" }, "no actions available")])));
  }
};

function connectionLine(c) {
  const parts = [`${c.target}: ${c.state}`];
  if (c.detail) parts.push(`(${c.detail})`);
  if (c.retry_in_seconds != null) parts.push(`next attempt ${clock(Date.parse(c.created_at) / 1000 + c.retry_in_seconds)}`);
  return h("div", { class: `connection ${c.state}` }, parts.join(" "));
}

// --- events and log ---------------------------------------------------------------

page.history = (entries) => {
  $("#events").replaceChildren();
  $("#log").replaceChildren();
  entries.forEach(page.entry);
};

page.entry = (entry) => {
  if (entry.type === "message") addMessage(entry);
  else if (entry.type === "log") addLog(entry);
};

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

// --- wiring -------------------------------------------------------------------

function showTab(name) {
  for (const b of document.querySelectorAll(".tabs button")) {
    b.classList.toggle("active", b.dataset.tab === name);
  }
  for (const tab of document.querySelectorAll(".tab")) tab.hidden = tab.id !== `tab-${name}`;
}

document.addEventListener("DOMContentLoaded", () => {
  for (const b of document.querySelectorAll(".tabs button")) b.onclick = () => showTab(b.dataset.tab);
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
});
