// The overlay page: receives cues over a WebSocket and renders their templates (see the kit's
// template.js for what they can contain). What a script draws has a page of its own, see
// feature-overlay.js.

import { renderTemplate } from "/static/common/template.js";
import { connect } from "./connection.js";

const stage = document.getElementById("stage");
const playing = new Set(); // { cue, element }, from when a cue arrives, before it is loaded

async function play(message) {
  const entry = { cue: message.cue, element: null };
  playing.add(entry);
  try {
    await show(message, entry);
  } catch (error) {
    playing.delete(entry);
    throw error;
  }
}

function stop(cue) {
  for (const entry of playing) {
    if (entry.cue !== cue) continue;
    entry.element?.remove();
    playing.delete(entry);
  }
}

async function show(message, entry) {
  // no-store: an edited template is picked up on the next cue, without restarting anything
  const response = await fetch(message.template_url, { cache: "no-store" });
  if (!response.ok) {
    console.error(`Template ${message.template_url} for cue ${message.cue}: ${response.status}`);
    return;
  }
  const element = document.createElement("div");
  element.className = "cue";
  element.dataset.cue = message.cue;
  element.innerHTML = await renderTemplate(await response.text(), {
    ...message.data,
    $assets: message.assets_url,
  });
  if (!playing.has(entry)) return; // stopped while it was loading
  entry.element = element;
  stage.append(element);
  setTimeout(() => {
    element.remove();
    playing.delete(entry);
  }, message.duration_ms);
}

connect("/ws", {
  onMessage(message) {
    if (message.type === "cue") play(message).catch(console.error);
    else if (message.type === "stop") stop(message.cue);
  },
});
