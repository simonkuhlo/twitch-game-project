// Drag and drop with Pointer Events, for mouse, pen and touch alike.
//
// The HTML drag and drop API does not work on touch screens and gives little control over the
// look, so this follows the pointer itself:
//
//   const { drag, draggable } = useDrag(onDrop, root);
//                                               root: a ref; only targets inside it count
//   html`<div ...${draggable(source)}>`         a draggable element (any JSON-able source)
//   html`<div data-drop=${JSON.stringify(t)}>`  a drop target
//   drag                                        null, or { source, x, y, over } while dragging
//
// A mouse drag starts once the pointer moved a few pixels; a touch drag after holding the
// finger still for a moment, so swiping still scrolls the page. Escape cancels. Pressing on a
// button, select, link or input inside a draggable element does not start a drag.

import { useState, useRef } from "/static/player.js";

const MOVE_PX = 6;
const HOLD_MS = 300;

// Set while a touch drag runs: the page must not scroll then. The listener has to exist before
// the touch starts, or the browser may already be scrolling when it asks.
let stopScrolling = false;
window.addEventListener("touchmove", (e) => { if (stopScrolling) e.preventDefault(); }, { passive: false });

function targetAt(x, y, root) {
  const el = document.elementFromPoint(x, y)?.closest("[data-drop]");
  return el && (!root || root.current?.contains(el)) ? JSON.parse(el.dataset.drop) : null;
}

// The end of a drag is no click on what happens to be under the pointer.
function ignoreNextClick() {
  const ignore = (e) => { e.stopPropagation(); e.preventDefault(); };
  window.addEventListener("click", ignore, { capture: true, once: true });
  setTimeout(() => window.removeEventListener("click", ignore, { capture: true }), 0);
}

export function useDrag(onDrop, root) {
  const [drag, setDrag] = useState(null);
  const dropRef = useRef(onDrop);
  dropRef.current = onDrop;

  function begin(e, source) {
    if ((e.pointerType === "mouse" && e.button !== 0) || e.target.closest("button, select, a, input")) return;
    const touch = e.pointerType === "touch";
    const start = { x: e.clientX, y: e.clientY };
    let active = false;
    let timer = null;

    const activate = (x, y) => {
      active = true;
      stopScrolling = touch;
      document.body.classList.add("dragging");
      setDrag({ source, x, y, over: targetAt(x, y, root) });
    };
    const finish = () => {
      clearTimeout(timer);
      stopScrolling = false;
      document.body.classList.remove("dragging");
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("pointercancel", finish);
      window.removeEventListener("keydown", key);
      window.removeEventListener("contextmenu", menu);
      setDrag(null);
    };
    const move = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      if (!active) {
        const far = Math.hypot(ev.clientX - start.x, ev.clientY - start.y) > MOVE_PX;
        if (touch) { if (far) finish(); return; } // a swipe: let the page scroll
        if (!far) return;
        activate(ev.clientX, ev.clientY);
        return;
      }
      setDrag((d) => d && { ...d, x: ev.clientX, y: ev.clientY, over: targetAt(ev.clientX, ev.clientY, root) });
    };
    const up = (ev) => {
      if (ev.pointerId !== e.pointerId) return;
      if (active) ignoreNextClick();
      const target = active ? targetAt(ev.clientX, ev.clientY, root) : null;
      finish();
      if (target) dropRef.current(source, target);
    };
    const key = (ev) => { if (ev.key === "Escape") finish(); };
    const menu = (ev) => { if (active || touch) ev.preventDefault(); }; // long press on touch

    if (touch) timer = setTimeout(() => activate(start.x, start.y), HOLD_MS);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("pointercancel", finish);
    window.addEventListener("keydown", key);
    window.addEventListener("contextmenu", menu);
  }

  const draggable = (source) => ({ onPointerDown: (e) => begin(e, source), "data-draggable": "" });
  return { drag, draggable };
}
