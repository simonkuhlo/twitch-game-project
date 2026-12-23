// The settings page (/settings): one form per config section, generated from the section's
// JSON schema by the kit's SchemaForm. The open section is kept in the URL (/settings#obs).
//
// Save and Revert are enabled only while the form's value differs from what was loaded
// (compared as JSON). Leaving with unsaved changes asks first, in the app and in the browser.
//
// Export downloads a section (or all of them) as a TOML file. Importing a file into a section
// only fills the form: the merged values are unsaved changes until Save. A *replace* import
// makes the save write a new file (`replace: true`). Importing into all sections shows what
// would change per section first and saves them together (`/api/config/import`).

import { html, useEffect, useRef, useState, api, ActionButton } from "/static/common/kit.js";
import { SchemaForm, firstUnreadable } from "/static/common/form/form.js";
import { useLeaveGuard } from "./shell.js";

/** @typedef {import("./types.js").SectionSummary} SectionSummary */
/** @typedef {import("./types.js").SectionDetails} SectionDetails */
/** @typedef {import("./types.js").ImportResult} ImportResult */
/** @typedef {import("./types.js").ImportAllResult} ImportAllResult */

const hashKey = () => decodeURIComponent(location.hash.slice(1));
const ALL = "*all";

const MODES = [
  ["add", "Add", "Your values stay; only what you don't have yet is added from the file."],
  ["override", "Override", "Like Add, but where both set something, the file wins."],
  ["replace", "Replace", "The file replaces the page's config file; everything else goes back to the defaults."],
];

const plural = (count, word) => `${count} ${word}${count === 1 ? "" : "s"}`;

export function Settings() {
  const [sections, setSections] = useState(/** @type {SectionSummary[] | null} */ (null));
  const [open, setOpen] = useState(/** @type {{ view: SectionDetails, message: string, generation: number } | null} */ (null));
  const [all, setAll] = useState(false);
  const [value, setValue] = useState(null);
  const [replace, setReplace] = useState(false);
  const [importing, setImporting] = useState(false);
  const [warnings, setWarnings] = useState(/** @type {string[]} */ ([]));
  const [problem, setProblem] = useState("");
  const [errors, setErrors] = useState([]);
  const generation = useRef(0);

  const loaded = open ? JSON.stringify(open.view.value) : null;
  const dirty = open !== null && (replace || JSON.stringify(value) !== loaded);
  const current = useRef({ dirty, title: "" });
  current.current = { dirty, title: open?.view.title ?? "" };
  useLeaveGuard(
    () => current.current.dirty,
    () => `Discard your unsaved changes to ${current.current.title}?`,
  );
  const mayLeave = () => !dirty || window.confirm(`Discard your unsaved changes to ${open.view.title}?`);

  const show = (view, message = "") => {
    generation.current += 1;
    setOpen({ view, message, generation: generation.current });
    setAll(false);
    setValue(view.value);
    setReplace(false);
    setImporting(false);
    setWarnings([]);
    setProblem("");
    setErrors([]);
  };

  const openSection = async (key, { discard = false } = {}) => {
    if (!discard && !mayLeave()) return;
    history.replaceState(null, "", `#${encodeURIComponent(key)}`);
    if (key === ALL) {
      setOpen(null);
      setAll(true);
      setProblem("");
      return;
    }
    try {
      show(await api("GET", `/api/config/${key}`));
    } catch (error) {
      setOpen(null);
      setProblem(error.message);
    }
  };

  useEffect(() => {
    api("GET", "/api/config").then((list) => {
      setSections(list);
      const key = hashKey();
      if (key === ALL || list.some((s) => s.key === key)) openSection(key, { discard: true });
    }, (error) => setProblem(error.message));
  }, []);

  const save = async () => {
    const view = open.view;
    const unreadable = firstUnreadable(value);
    if (unreadable) {
      setProblem(unreadable.message);
      return;
    }
    setProblem("");
    setErrors([]);
    try {
      const saved = await api("PUT", `/api/config/${view.key}`, { value, version: view.version, replace });
      const count = saved.changed.length;
      show(saved, count ? `Saved ${plural(count, "change")}.` : replace ? "Saved a new file." : "Nothing changed.");
    } catch (error) {
      setProblem(error.message); // the form still holds the refused changes
      setErrors(error.errors);
    }
  };

  /** Put an import's result into the form as unsaved changes. */
  const imported = (/** @type {ImportResult} */ result) => {
    generation.current += 1;
    setOpen({ ...open, message: "", generation: generation.current });
    setValue(result.value);
    setReplace(result.replace);
    setImporting(false);
    setWarnings(result.warnings);
    setErrors([]);
    const count = result.changed.length;
    setProblem("");
    return count
      ? `Loaded ${plural(count, "change")} into the form: check them, then Save (or Revert).`
      : result.replace
        ? "The file sets nothing new; Save still writes it as the new config file."
        : "The file changes nothing here.";
  };

  const key = open?.view.key;
  return html`
    <main class="single">
      <section class="panel settings">
        <div id="section-list">
          <ul id="sections">
            ${(sections ?? []).map((s) => html`
              <li key=${s.key}><button class=${s.key === key ? "active" : ""} data-key=${s.key}
                onClick=${() => openSection(s.key)}>${s.title}</button></li>`)}
          </ul>
          <ul class="all-pages">
            <li><button class=${all ? "active" : ""} onClick=${() => openSection(ALL)}>All pages: export / import</button></li>
            <li><a class="setup-link" href="/setup">Guided setup</a></li>
            <li><a class="setup-link" href="/setup/internet">Player page on the internet</a></li>
          </ul>
        </div>
        <div id="section">
          ${!open && !all && !problem && html`<p class="muted">Choose a section.</p>`}
          ${!open && !all && problem && html`<p class="result bad">${problem}</p>`}
          ${all && html`<${AllPages} />`}
          ${open && html`
            <div>
              <div class="section-head">
                <h3>${open.view.title}</h3>
                <code class="muted">${open.view.file}</code>
                <span class="muted">Takes effect after a ${open.view.applies}.</span>
              </div>
              ${open.view.error && html`<p class="result bad">The current configuration is invalid: ${open.view.error}</p>`}
              <div class="section-actions">
                <${ActionButton} class="primary" disabled=${!dirty} action=${save}>Save<//>
                <button disabled=${!dirty} onClick=${() => openSection(open.view.key, { discard: true })}>Revert</button>
                ${problem
                  ? html`<span class="result bad">${problem}</span>`
                  : html`<span class=${`result ${dirty ? "" : "ok"}`}>${open.message}</span>`}
                <span class="grow"></span>
                <${ExportMenu} end href=${`/api/config/${open.view.key}/export`} />
                <button aria-expanded=${importing} onClick=${() => setImporting(!importing)}>Import…</button>
              </div>
              ${importing && html`
                <${ImportForm}
                  label=${`Import into ${open.view.title}`}
                  submit="Load into form"
                  onImport=${async (text, mode) => {
                    if (dirty && !window.confirm(`Discard your unsaved changes to ${open.view.title}?`)) return;
                    const result = await api("POST", `/api/config/${open.view.key}/import`, { text, mode });
                    const message = imported(result);
                    setOpen((o) => ({ ...o, message }));
                  }} />`}
              ${replace && html`<p class="notice">Saving writes a new <code>${open.view.file}</code> (comments in it are lost).</p>`}
              <${Warnings} items=${warnings} />
              ${errors.length > 0 && html`
                <ul class="error-list">
                  ${errors.map((e) => html`<li><code>${e.path.join(".") || "(section)"}</code>: ${e.message}</li>`)}
                </ul>`}
              <${SchemaForm} key=${`${open.view.key}#${open.generation}`}
                schema=${open.view.schema} value=${value} onChange=${setValue}
                overrides=${open.view.overrides} secrets=${open.view.secrets} errors=${errors} />
            </div>`}
        </div>
      </section>
    </main>`;
}

/** Two download links: the values that differ from the defaults, or all of them. */
function ExportMenu({ href, end = false }) {
  return html`
    <details class=${end ? "menu end" : "menu"}>
      <summary>Export</summary>
      <div class="menu-items" onClick=${(e) => { e.currentTarget.closest("details").open = false; }}>
        <a href=${`${href}?content=changes`} download>Only my changes</a>
        <a href=${`${href}?content=full`} download>All values (with defaults)</a>
      </div>
    </details>`;
}

/** A file, a mode and a button. `onImport(text, mode)` may throw an ApiError. */
function ImportForm({ label, submit, onImport }) {
  const [file, setFile] = useState(/** @type {File | null} */ (null));
  const [mode, setMode] = useState("add");
  const [problem, setProblem] = useState("");
  const [errors, setErrors] = useState([]);
  const run = async () => {
    setProblem("");
    setErrors([]);
    try {
      await onImport(await file.text(), mode);
    } catch (error) {
      setProblem(error.message);
      setErrors(error.errors ?? []);
    }
  };
  return html`
    <fieldset class="import-form">
      <legend>${label}</legend>
      <input type="file" accept=".toml,text/plain" aria-label="Settings file"
        onChange=${(e) => setFile(e.currentTarget.files[0] ?? null)} />
      <div class="modes">
        ${MODES.map(([key, name, help]) => html`
          <label key=${key}>
            <input type="radio" name="import-mode" value=${key} checked=${mode === key}
              onChange=${() => setMode(key)} />
            <b>${name}</b> <span class="muted">${help}</span>
          </label>`)}
      </div>
      <div class="row">
        <${ActionButton} disabled=${!file} action=${run}>${submit}<//>
        ${problem && html`<span class="result bad">${problem}</span>`}
      </div>
      ${errors.length > 0 && html`
        <ul class="error-list">
          ${errors.map((e) => html`<li><code>${e.path.join(".") || "(file)"}</code>: ${e.message}</li>`)}
        </ul>`}
    </fieldset>`;
}

function Warnings({ items }) {
  return items.length > 0 && html`
    <ul class="warning-list">${items.map((w) => html`<li>${w}</li>`)}</ul>`;
}

/** Export of every section in one file, and importing such a file: preview, then apply. */
function AllPages() {
  const [preview, setPreview] = useState(/** @type {{ text: string, mode: string, result: ImportAllResult } | null} */ (null));
  const [message, setMessage] = useState("");

  const apply = async () => {
    const versions = Object.fromEntries(preview.result.sections.map((s) => [s.key, s.version]));
    const body = { text: preview.text, mode: preview.mode, apply: true, versions };
    const result = await api("POST", "/api/config/import", body);
    const count = result.sections.filter((s) => s.changed.length > 0).length;
    setPreview(null);
    setMessage(`Saved changes to ${plural(count, "page")}.`);
  };

  const changed = preview?.result.sections.filter((s) => s.changed.length > 0) ?? [];
  return html`
    <div>
      <div class="section-head"><h3>All pages</h3></div>
      <p class="muted">One file with the settings of every page, e.g. to move a setup to another computer.
        Secrets and values from <code>.local.toml</code> files or variables are never exported.</p>
      <div class="section-actions">
        <${ExportMenu} href="/api/config/export" />
        ${message && html`<span class="result ok">${message}</span>`}
      </div>
      <${ImportForm} label="Import all pages" submit="Show changes" onImport=${async (text, mode) => {
        setMessage("");
        setPreview(null);
        setPreview({ text, mode, result: await api("POST", "/api/config/import", { text, mode }) });
      }} />
      ${preview && html`
        <div class="import-preview">
          <${Warnings} items=${preview.result.warnings} />
          ${changed.length === 0
            ? html`<p class="muted">The file changes nothing here.</p>`
            : html`
              <ul id="import-changes">
                ${changed.map((s) => html`
                  <li key=${s.key}><b>${s.title}</b>: ${s.changed.map((p) => p.join(".")).join(", ")}
                    <${Warnings} items=${s.warnings} /></li>`)}
              </ul>`}
          <div class="row">
            <${ActionButton} class="primary" disabled=${changed.length === 0} action=${apply}>
              Save ${plural(changed.length, "page")}<//>
            <button onClick=${() => setPreview(null)}>Cancel</button>
          </div>
        </div>`}
    </div>`;
}
