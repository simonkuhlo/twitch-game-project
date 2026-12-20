// The overlay page: receives cues over a WebSocket and renders their templates.
//
// Templates are plain HTML files with {{ placeholders }}. Values come from the cue's data;
// {{ $assets }} is the URL of the feature's asset folder, for images and sounds.
// {{#each list}}...{{/each}} repeats its content for every entry of a list (blocks can
// nest); inside, the entry's fields are placeholders too, plus {{ $item }}, {{ $index }}
// (0-based) and {{ $number }} (1-based).
// {{> path }} includes another template from the feature's assets (path is relative to
// {{ $assets }}, e.g. {{> cues/card-style.html }}). Included templates use the same context and
// can contain placeholders, each blocks and further includes. A {field} in the path is
// replaced by that value, e.g. {{> cues/details/{kind}.html }}: one file per kind. Such a
// value may only contain letters, digits, _ and -, so it can't leave the asset folder.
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

const TAG = /\{\{\s*(#each\s+([$\w.]+)|\/each|>\s*((?:[^\s{}]|\{[$\w.]+\})+)|[$\w.]+)\s*\}\}/g;

// Parses a template into a tree of text, placeholder, each and include nodes.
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
    } else if (match[3] !== undefined) {
      parent.children.push({ include: match[3] });
    } else {
      parent.children.push({ path: match[1] });
    }
  }
  stack.at(-1).children.push({ text: template.slice(last) });
  return root.children;
}

async function renderNodes(nodes, context, active) {
  const parts = [];
  for (const node of nodes) {
    if (node.text !== undefined) {
      parts.push(node.text);
    } else if (node.path !== undefined) {
      parts.push(escapeHtml(lookup(context, node.path)));
    } else if (node.include !== undefined) {
      parts.push(await renderInclude(node.include, context, active));
    } else {
      const list = lookup(context, node.each);
      if (!Array.isArray(list)) continue;
      for (const [index, item] of list.entries()) {
        const fields = item !== null && typeof item === "object" ? item : {};
        const inner = { ...context, ...fields, $item: item, $index: index, $number: index + 1 };
        parts.push(await renderNodes(node.children, inner, active));
      }
    }
  }
  return parts.join("");
}

// Fills the {field} parts of an include path; null if a value isn't a plain name.
function includePath(path, context) {
  let valid = true;
  const filled = path.replace(/\{([$\w.]+)\}/g, (_, field) => {
    const value = String(lookup(context, field) ?? "");
    if (!/^[\w-]+$/.test(value)) valid = false;
    return value;
  });
  return valid ? filled : null;
}

async function renderInclude(template, context, active) {
  const base = context.$assets;
  if (!base) return "";
  const path = includePath(template, context);
  if (path === null) {
    console.error(`Template include ${template}: a {field} is empty or not a plain name`);
    return "";
  }
  const url = `${base}/${path.replace(/^\/+/, "")}`;
  if (active.has(url)) {
    console.error(`Template include cycle: ${url}`);
    return "";
  }
  const response = await fetch(url, { cache: "no-store" });
  if (!response.ok) {
    console.error(`Template include ${url}: ${response.status}`);
    return "";
  }
  const nested = new Set(active);
  nested.add(url);
  return renderTemplate(await response.text(), context, nested);
}

async function renderTemplate(template, context, active = new Set()) {
  // Comments go first, so templates can document their {{ placeholders }} in them.
  return renderNodes(parse(template.replace(/<!--[\s\S]*?-->/g, "")), context, active);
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
  element.innerHTML = await renderTemplate(await response.text(), {
    ...message.data,
    $assets: message.assets_url,
  });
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
