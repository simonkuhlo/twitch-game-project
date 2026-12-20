// The shared frontend kit: everything pages of the manager and the player page build on.
// Served by both web servers at /static/common/ (tg_runtime.webserver.mount_kit), no build step:
//
//   import { html, render, useState, api, useSocket, ActionButton } from "/static/common/kit.js";
//
// - html, render, hooks: Preact + htm (vendor/htm-preact.js). Components are functions
//   returning html`<div>...</div>` templates.
// - api(method, path, body) / ApiError: JSON calls with the X-Tgame header (api.js).
// - useSocket(path, onMessage): a reconnecting WebSocket as a hook (socket.js).
// - ActionButton, StatusPill, Banner, loadStyles: small building blocks (components.js).
// - The schema form lives next to it in form/ (import it from /static/common/form/form.js).

export {
  html, render, h, Component, createContext,
  useState, useEffect, useMemo, useCallback, useRef, useContext, useReducer, useLayoutEffect,
} from "./vendor/htm-preact.js";
export { api, ApiError } from "./api.js";
export { useSocket } from "./socket.js";
export { ActionButton, StatusPill, Banner, loadStyles } from "./components.js";
