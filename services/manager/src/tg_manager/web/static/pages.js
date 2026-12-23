// The page registry: every page of the manager UI. The server answers every path with the
// app shell (app.js), which shows the page registered for it.
//
// Adding a page = one module exporting a component + one entry here. A page component gets no
// props; it reads the system state with useStore() (store.js) and uses the shell's helpers
// with useShell() (shell.js): act(), flash(), navigate() and a guard against leaving.

import { Dashboard } from "./dashboard.js";
import { InternetSetup } from "./internet.js";
import { Settings } from "./settings.js";
import { Setup } from "./setup.js";

/** `parent`: a page below another one, which the header highlights instead.
 * @type {{ path: string, title: string, component: () => unknown, parent?: string }[]} */
export const pages = [
  { path: "/", title: "Dashboard", component: Dashboard },
  { path: "/settings", title: "Settings", component: Settings },
  { path: "/setup", title: "Setup", component: Setup },
  { path: "/setup/internet", title: "Internet setup", component: InternetSetup, parent: "/setup" },
];
