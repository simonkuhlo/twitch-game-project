// A WebSocket to the page's own server that reconnects by itself.

import { useEffect, useRef, useState } from "./vendor/htm-preact.js";

const FIRST_RETRY_MS = 500;
const LAST_RETRY_MS = 8000;

// useSocket(path, onMessage): connects to ws(s)://<this host><path> while the component is
// mounted, calls onMessage(data) with every parsed JSON message, and returns whether it is
// connected. After a drop (e.g. the server restarts) it retries with a growing pause.
export function useSocket(path, onMessage) {
  const [connected, setConnected] = useState(false);
  const handler = useRef(onMessage);
  handler.current = onMessage; // the latest callback, without reconnecting when it changes

  useEffect(() => {
    let socket = null;
    let timer = null;
    let stopped = false;
    let pause = FIRST_RETRY_MS;
    const open = () => {
      const scheme = location.protocol === "https:" ? "wss" : "ws";
      socket = new WebSocket(`${scheme}://${location.host}${path}`);
      socket.onopen = () => { pause = FIRST_RETRY_MS; setConnected(true); };
      socket.onmessage = (event) => handler.current(JSON.parse(event.data));
      socket.onclose = () => {
        setConnected(false);
        if (stopped) return;
        timer = setTimeout(open, pause);
        pause = Math.min(pause * 2, LAST_RETRY_MS);
      };
    };
    open();
    return () => {
      stopped = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [path]);

  return connected;
}
