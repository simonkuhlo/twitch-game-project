// Opens the player page's admin area in a new tab, without a login there: the manager asks for a
// link that works once (POST /api/admin-link).

import { api } from "/static/common/kit.js";

/** @param {string | null} feature whose guided setup to open; null: the start of the admin area */
export async function openAdmin(feature = null) {
  const tab = window.open("", "_blank"); // before asking: later, browsers block it as a pop-up
  if (!tab) throw new Error("The browser blocked the new tab. Allow pop-ups for this page and try again.");
  try {
    const { url } = await api("POST", "/api/admin-link", { feature });
    tab.opener = null;
    tab.location.replace(url);
  } catch (error) {
    tab.close();
    throw error;
  }
}
