// What the guided setups share (setup.js, internet.js): the list of steps with the open one, and
// the small parts the steps are made of.

import { html, useState } from "/static/common/kit.js";

/**
 * The steps on the left, the open one on the right. The open step is part of the address
 * (/setup#twitch). `done(props)` reads the state of the running system.
 * @param {{ steps: { key: string, title: string, component: Function, done: Function }[],
 *   props: object, leave?: unknown }} args `leave`: shown next to Next, except in the last step
 */
export function Wizard({ steps, props, leave = null }) {
  const [open, setOpen] = useState(() => location.hash.slice(1));
  const go = (key) => {
    history.replaceState(null, "", `#${key}`);
    setOpen(key);
  };
  const index = Math.max(0, steps.findIndex((s) => s.key === open));
  const step = steps[index];
  const last = index === steps.length - 1;
  const done = step.done(props);
  return html`
    <main class="single">
      <section class="panel setup">
        <ol class="setup-steps" aria-label="Setup steps">
          ${steps.map((s, i) => {
            const isDone = s.done(props);
            return html`
              <li key=${s.key} class=${isDone ? "done" : ""}>
                <button aria-current=${s === step ? "step" : null} onClick=${() => go(s.key)}>
                  <span class="mark" title=${isDone ? "Done" : "Not done"}>${isDone ? "✓" : i + 1}</span>${s.title}
                </button>
              </li>`;
          })}
        </ol>
        <div class="setup-step" key=${step.key}>
          <h3>${step.title}</h3>
          <${step.component} ...${props} />
          <div class="setup-nav">
            ${index > 0 && html`<button onClick=${() => go(steps[index - 1].key)}>Back</button>`}
            ${!last && html`
              <button class=${done ? "primary" : ""} onClick=${() => go(steps[index + 1].key)}>
                ${done ? "Next" : "Skip this step"}</button>`}
            <span class="grow"></span>
            ${!last && leave}
          </div>
        </div>
      </section>
    </main>`;
}

export function Status({ tone = "", children }) {
  return html`<div class=${`status ${tone}`.trim()} role=${tone === "bad" ? "alert" : "status"}>${children}</div>`;
}

/** Runs an action and keeps its error for the step: [problem, run(action) → action, clear]. */
export function useProblem() {
  const [problem, setProblem] = useState("");
  const guarded = (action) => async () => {
    setProblem("");
    try {
      await action();
    } catch (error) {
      const places = (error.errors ?? []).map((e) => `${e.path.join(".")}: ${e.message}`);
      setProblem([error.message, ...places].join(". "));
    }
  };
  return [problem, guarded];
}

export function Copy({ text }) {
  const [copied, setCopied] = useState(false);
  return html`
    <div class="copy">
      <code>${text}</code>
      <button class="small" onClick=${async () => {
        await navigator.clipboard.writeText(text);
        setCopied(true);
      }}>${copied ? "Copied" : "Copy"}</button>
    </div>`;
}
