// The connection of an overlay page to the game. It is opened again whenever it is lost.

const RETRY_MS = 1000;

const status = document.getElementById("status");
const debug = new URLSearchParams(location.search).has("debug");
document.body.classList.toggle("debug", debug);

// onLost is called after every failed attempt, too.
export function connect(path, { onMessage, onLost = () => {} }) {
  const socket = new WebSocket(`ws://${location.host}${path}`);
  socket.addEventListener("open", () => {
    status.hidden = true;
  });
  socket.addEventListener("message", (event) => onMessage(JSON.parse(event.data)));
  socket.addEventListener("close", () => {
    onLost();
    if (debug) {
      status.textContent = "Disconnected, retrying…";
      status.hidden = false;
    }
    setTimeout(() => connect(path, { onMessage, onLost }), RETRY_MS);
  });
}
