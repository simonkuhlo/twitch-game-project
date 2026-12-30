// The overlay page: receives cues over a WebSocket and renders their templates (see the kit's
// template.js for what they can contain). Live cues are drawn by scripts, see live.js.

import { renderTemplate } from "/static/common/template.js";
import { connect } from "./connection.js";
import { LiveCues } from "./live.js";

const stage = document.getElementById("stage");
const live = new LiveCues(stage);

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
  element.innerHTML = await renderTemplate(await response.text(), {
    ...message.data,
    $assets: message.assets_url,
  });
  stage.append(element);
  setTimeout(() => element.remove(), message.duration_ms);
}

connect("/ws", {
  onMessage(message) {
    if (message.type === "cue") play(message).catch(console.error);
    else live.receive(message);
  },
  onLost: () => live.disconnected(),
});
