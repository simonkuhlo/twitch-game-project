// Small components both UIs use. They render class names only; each UI's stylesheet styles
// them (`pill`, `banner`, `button`), so they fit either look.

import { html, useState } from "./vendor/htm-preact.js";

// A button that runs an async action, disables itself meanwhile and asks first if `confirm`.
// Errors go to `onError(error)`, or to an alert.
export function ActionButton({ action, confirm, children, class: cls = "", disabled = false, onError, title }) {
  const [busy, setBusy] = useState(false);
  const run = async () => {
    if (confirm && !window.confirm(confirm)) return;
    setBusy(true);
    try {
      await action();
    } catch (e) {
      (onError || ((err) => window.alert(err.message)))(e);
    } finally {
      setBusy(false);
    }
  };
  return html`<button class=${cls} title=${title} disabled=${disabled || busy} onClick=${run}>${children}</button>`;
}

// A short status label, e.g. <${StatusPill} tone="running">running<//>.
export function StatusPill({ tone = "", title, children }) {
  return html`<span class=${`pill ${tone}`.trim()} title=${title}>${children}</span>`;
}

// A message across the page; `tone` is e.g. "error", "notice" or "prompt".
export function Banner({ tone = "", children }) {
  return html`<div class=${`banner ${tone}`.trim()} role=${tone === "error" ? "alert" : "status"}>${children}</div>`;
}

// Loads a stylesheet once, e.g. from a feature's admin module: loadStyles("/f/key/x.css").
export function loadStyles(href) {
  if (document.querySelector(`link[rel="stylesheet"][href="${href}"]`)) return;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = href;
  document.head.append(link);
}
