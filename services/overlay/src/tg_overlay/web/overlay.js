// The overlay page: receives cues over a WebSocket and renders their templates.
//
// Templates are plain HTML files with {{ placeholders }}. Values come from the cue's data;
// {{ $assets }} is the URL of the feature's asset folder, for images and sounds.
// {{#each list}}...{{/each}} repeats its content for every entry of a list (blocks can
// nest); inside, the entry's fields are placeholders too, plus {{ $item }}, {{ $index }}
// (0-based) and {{ $number }} (1-based).
// HTML comments are removed before rendering.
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

const TAG = /\{\{\s*(#each\s+([$\w.]+)|\/each|[$\w.]+)\s*\}\}/g;

// Parses a template into a tree of text, placeholder and each nodes.
function parse(template) {
  const root = { children: [] };
  const stack = [root];
  let last = 0;
  for (const match of template.matchAll(TAG)) {
    const parent = stack.at(-1);
    parent.children.push({ text: template.slice(last, match.index) });
    last = match.index + match[0].length;
    if (match[2] !== undefined) {
      const block = { each: match[2], children: [] };
      parent.children.push(block);
      stack.push(block);
    } else if (match[1] === "/each") {
      if (stack.length > 1) stack.pop();
      else parent.children.push({ text: match[0] }); // a stray {{/each}} stays visible
    } else {
      parent.children.push({ path: match[1] });
    }
  }
  stack.at(-1).children.push({ text: template.slice(last) });
  return root.children;
}

function renderNodes(nodes, context) {
  return nodes
    .map((node) => {
      if (node.text !== undefined) return node.text;
      if (node.path !== undefined) return escapeHtml(lookup(context, node.path));
      const list = lookup(context, node.each);
      if (!Array.isArray(list)) return "";
      return list
        .map((item, index) => {
          const fields = item !== null && typeof item === "object" ? item : {};
          const inner = { ...context, ...fields, $item: item, $index: index, $number: index + 1 };
          return renderNodes(node.children, inner);
        })
        .join("");
    })
    .join("");
}

function render(template, context) {
  // Comments go first, so templates can document their {{ placeholders }} in them.
  return renderNodes(parse(template.replace(/<!--[\s\S]*?-->/g, "")), context);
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
