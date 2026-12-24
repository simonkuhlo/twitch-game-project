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
// - useRouter, useLocation, navigate, pathBelow, useQueryState, useLeaveGuard: pages with
//   addresses (router.js).
// - SearchBox, Choice, DataTable, nextSort: lists to search, filter and sort (lists.js).
// - Guided setups (Wizard, Status, useProblem, Copy) are in wizard.js, imported on its own.
// - The schema form lives next to it in form/ (import it from /static/common/form/form.js).

export {
  html, render, h, Component, createContext,
  useState, useEffect, useMemo, useCallback, useRef, useContext, useReducer, useLayoutEffect,
} from "./vendor/htm-preact.js";
export { api, ApiError } from "./api.js";
export { useSocket } from "./socket.js";
export { ActionButton, StatusPill, Banner, loadStyles } from "./components.js";
export {
  navigate, pathBelow, useLeaveGuard, useLocation, useQueryState, useRouter,
} from "./router.js";
export { Choice, DataTable, SearchBox, nextSort } from "./lists.js";
