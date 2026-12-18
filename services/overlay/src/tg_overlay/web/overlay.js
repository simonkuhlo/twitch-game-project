// The overlay page: receives cues over a WebSocket and renders their templates.
//
// Templates are plain HTML files with {{ placeholders }}. Values come from the cue's data;
// {{ $assets }} is the URL of the feature's asset folder, for images and sounds.
// All values are HTML-escaped, so viewer names can't inject markup.

const stage = document.getElementById("stage");
const status = document.getElementById("status");
const debug = new URLSearchParams(location.search).has("debug");
document.body.classList.toggle("debug", debug);

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function lookup(context, path) {
  return path.split(".").reduce((value, key) => value?.[key], context);
}

function render(template, context) {
  return template.replace(/\{\{\s*([$\w.]+)\s*\}\}/g, (_, path) => escapeHtml(lookup(context, path)));
}

async function play(message) {
  // no-store: an edited template is picked up on the next cue, without restarting anything
  const response = await fetch(message.template_url, { cache: "no-store" });
  if (!response.ok) {
    console.error(`Template ${message.template_url} for cue ${message.cue}: ${response.status}`);
    return;
  }
  const element = document.createElement("div");
  element.className = "cue";
  element.dataset.cue = message.cue;
  element.innerHTML = render(await response.text(), { ...message.data, $assets: message.assets_url });
  stage.append(element);
  setTimeout(() => element.remove(), message.duration_ms);
}

function connect() {
  const socket = new WebSocket(`ws://${location.host}/ws`);
  socket.addEventListener("open", () => {
    status.hidden = true;
  });
  socket.addEventListener("message", (event) => {
    const message = JSON.parse(event.data);
    if (message.type === "cue") play(message).catch(console.error);
  });
  socket.addEventListener("close", () => {
    if (debug) {
      status.textContent = "Disconnected, retrying…";
      status.hidden = false;
    }
    setTimeout(connect, 1000);
  });
}

connect();
