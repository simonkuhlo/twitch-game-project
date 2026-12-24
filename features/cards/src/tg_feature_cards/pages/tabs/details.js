// One card in full, in a dialog over the page. Escape, the button or a click beside it close it.

import { html, useEffect, useRef } from "/static/player.js";
import { Card } from "../card.js";

export function CardDialog({ card, data, onClose, children }) {
  const dialog = useRef(null);
  useEffect(() => { dialog.current.showModal(); }, []);
  const rarity = data.rarities.find((r) => r.key === card.rarity);
  return html`
    <dialog ref=${dialog} class="card-dialog" aria-label=${card.name} onClose=${onClose}
      onClick=${(e) => { if (e.target === dialog.current) dialog.current.close(); }}>
      <div class="card-dialog-content">
        <${Card} card=${card} rarity=${rarity} variant="detailed" />
        ${data.owned && html`
          <p class="muted small">${data.owned[card.id] === 1 ? "1 copy" : `${data.owned[card.id]} copies`}</p>`}
        ${children}
        <button type="button" onClick=${() => dialog.current.close()}>Close</button>
      </div>
    </dialog>`;
}
