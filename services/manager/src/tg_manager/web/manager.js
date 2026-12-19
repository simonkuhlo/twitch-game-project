// Shared by both manager pages (dashboard.js and settings.js): the HTTP helper, the
// WebSocket, and what every page shows: the header (status, Start/Stop/Restart) and banners.
//
// A page script loads after this one and fills in `page` to receive what arrives over the
// WebSocket: `state(s)` after the header is drawn, `history(entries)` and `entry(e)`.

"use strict";

const { h } = SchemaForm;
const $ = (selector) => document.querySelector(selector);

const page = { state() {}, history() {}, entry() {} };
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
      case "history": page.history(update.entries); break;
      case "state": renderState(update); break;
      default: page.entry(update);
    }
  };
}

// --- header and banners -------------------------------------------------------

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
  $("#system-start").disabled = s.services.length > 0 && s.services.every((x) => x.state === "running");
  $("#system-stop").disabled = !s.services.some((x) => x.state === "running");

  const banners = [];
  for (const prompt of s.prompts) {
    banners.push(h("div", { class: "banner prompt" },
      h("span", { class: "grow" }, prompt.text),
      prompt.url ? h("a", { href: prompt.url, target: "_blank", rel: "noopener" }, "Open") : null));
  }
  if (s.system.config_error) {
    banners.push(h("div", { class: "banner error" },
      h("div", { class: "grow" }, h("strong", {}, "The configuration is invalid. "),
        "Fix it in ", h("a", { href: "/settings" }, "Settings"), " (or the files), then press Start.",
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

  page.state(s);
}

function clock(time) {
  const date = typeof time === "number" ? new Date(time * 1000) : new Date(time);
  return date.toLocaleTimeString([], { hour12: false });
}

// --- wiring -------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  for (const link of document.querySelectorAll("header nav a")) {
    link.classList.toggle("active", link.pathname === location.pathname);
  }
  for (const action of ["start", "stop", "restart"]) {
    const button = $(`#system-${action}`);
    button.onclick = () => act(button, "POST", `/api/system/${action}`);
  }
  connect();
});
