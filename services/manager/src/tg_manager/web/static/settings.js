// The settings page (/settings): one form per config section, generated from the section's
// JSON schema by the kit's SchemaForm. The open section is kept in the URL (/settings#obs).
//
// Save and Revert are enabled only while the form's value differs from what was loaded
// (compared as JSON). Leaving with unsaved changes asks first, in the app and in the browser.

import { html, useEffect, useRef, useState, api, ActionButton } from "/static/common/kit.js";
import { SchemaForm, firstUnreadable } from "/static/common/form/form.js";
import { useLeaveGuard } from "./shell.js";

/** @typedef {import("./types.js").SectionSummary} SectionSummary */
/** @typedef {import("./types.js").SectionDetails} SectionDetails */

const hashKey = () => decodeURIComponent(location.hash.slice(1));

export function Settings() {
  const [sections, setSections] = useState(/** @type {SectionSummary[] | null} */ (null));
  const [open, setOpen] = useState(/** @type {{ view: SectionDetails, message: string, generation: number } | null} */ (null));
  const [value, setValue] = useState(null);
  const [problem, setProblem] = useState("");
  const [errors, setErrors] = useState([]);
  const generation = useRef(0);

  const loaded = open ? JSON.stringify(open.view.value) : null;
  const dirty = open !== null && JSON.stringify(value) !== loaded;
  const current = useRef({ dirty, title: "" });
  current.current = { dirty, title: open?.view.title ?? "" };
  useLeaveGuard(
    () => current.current.dirty,
    () => `Discard your unsaved changes to ${current.current.title}?`,
  );

  const show = (view, message = "") => {
    generation.current += 1;
    setOpen({ view, message, generation: generation.current });
    setValue(view.value);
    setProblem("");
    setErrors([]);
  };

  const openSection = async (key, { discard = false } = {}) => {
    if (!discard && dirty && !window.confirm(`Discard your unsaved changes to ${open.view.title}?`)) return;
    history.replaceState(null, "", `#${encodeURIComponent(key)}`);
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
      if (list.some((s) => s.key === hashKey())) openSection(hashKey(), { discard: true });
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
      const saved = await api("PUT", `/api/config/${view.key}`, { value, version: view.version });
      const count = saved.changed.length;
      show(saved, count ? `Saved ${count} change${count > 1 ? "s" : ""}.` : "Nothing changed.");
    } catch (error) {
      setProblem(error.message); // the form still holds the refused changes
      setErrors(error.errors);
    }
  };

  const key = open?.view.key;
  return html`
    <main class="single">
      <section class="panel settings">
        <ul id="sections">
          ${(sections ?? []).map((s) => html`
            <li key=${s.key}><button class=${s.key === key ? "active" : ""} data-key=${s.key}
              onClick=${() => openSection(s.key)}>${s.title}</button></li>`)}
        </ul>
        <div id="section">
          ${!open && !problem && html`<p class="muted">Choose a section.</p>`}
          ${!open && problem && html`<p class="result bad">${problem}</p>`}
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
                  : !dirty && html`<span class="result ok">${open.message}</span>`}
              </div>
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
