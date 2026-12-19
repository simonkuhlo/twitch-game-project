// The settings page (/settings): one form per config section, built by form.js from the
// section's JSON schema. The open section is kept in the URL (/settings#obs).
//
// Save and Revert stay disabled until the form differs from what was loaded. "Differs" is
// decided by comparing form.get() with its value right after building, so the form's own
// normalisation (defaults filled in, key order) never counts as a change.

"use strict";

let current = null; // { view, dirty(): boolean }

async function loadSections() {
  const sections = await api("GET", "/api/config");
  $("#sections").replaceChildren(...sections.map((section) =>
    h("li", {}, h("button", { "data-key": section.key, onclick: () => openSection(section.key) },
      section.title))));
  const wanted = decodeURIComponent(location.hash.slice(1));
  if (sections.some((s) => s.key === wanted)) openSection(wanted);
}

async function openSection(key, { discard = false } = {}) {
  if (!discard && current?.dirty() && !confirm(`Discard your unsaved changes to ${current.view.title}?`)) return;
  for (const b of document.querySelectorAll("#sections button")) {
    b.classList.toggle("active", b.dataset.key === key);
  }
  history.replaceState(null, "", `#${encodeURIComponent(key)}`);
  try {
    showSection(await api("GET", `/api/config/${key}`));
  } catch (error) {
    current = null;
    $("#section").replaceChildren(h("p", { class: "result bad" }, error.message));
  }
}

function showSection(view, message) {
  const form = SchemaForm.build(view);
  // null when a field can't be read (invalid JSON in a text box): that counts as changed,
  // so Save stays clickable and reports the problem.
  const snapshot = () => { try { return JSON.stringify(form.get()); } catch { return null; } };
  const loaded = snapshot();
  const dirty = () => snapshot() !== loaded;
  current = { view, dirty };

  const result = h("span", { class: "result ok" }, message || "");
  const errors = h("ul", { class: "error-list" });
  const save = h("button", { class: "primary", onclick: () => saveSection(form, save, result, errors) }, "Save");
  const revert = h("button", { onclick: () => openSection(view.key, { discard: true }) }, "Revert");
  const refresh = () => {
    const changed = dirty();
    save.disabled = !changed || save.dataset.busy === "1";
    revert.disabled = !changed;
    if (changed && result.className === "result ok") result.textContent = "";
  };
  // Typing fires input/change; adding, removing and moving list entries are button clicks.
  // These listeners sit on the form's root, so they run after the control has updated.
  for (const type of ["input", "change", "click"]) form.el.addEventListener(type, refresh);
  refresh();

  $("#section").replaceChildren(h("div", {},
    h("div", { class: "section-head" },
      h("h3", {}, view.title),
      h("code", { class: "muted" }, view.file),
      h("span", { class: "muted" }, `Takes effect after a ${view.applies}.`)),
    view.error ? h("p", { class: "result bad" }, `The current configuration is invalid: ${view.error}`) : null,
    h("div", { class: "section-actions" }, save, revert, result),
    errors,
    form.el));
}

async function saveSection(form, button, result, errors) {
  const { view } = current;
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
  button.dataset.busy = "1";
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
    button.dataset.busy = "";
    button.disabled = false; // the form still holds the rejected changes
  }
}

// --- wiring -------------------------------------------------------------------

window.addEventListener("beforeunload", (event) => {
  if (current?.dirty()) event.preventDefault(); // the browser asks "Leave site?"
});

document.addEventListener("DOMContentLoaded", () => {
  loadSections().catch((error) =>
    $("#section").replaceChildren(h("p", { class: "result bad" }, error.message)));
});
