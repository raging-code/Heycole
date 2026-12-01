// Live events over the WebSocket (see live.py on the server). The token goes in the FIRST MESSAGE,
// never in the URL. Reconnects by itself with a growing pause, and notices a silent connection
// because the server sends a heartbeat every 15 seconds.
const SILENCE_MS = 40000;

export function socketUrl(loc = window.location) {
  return `${loc.protocol === "https:" ? "wss:" : "ws:"}//${loc.host}/api/ws`;
}

/**
 * connectLive({ token, replay, onStatus, onReady, onEvent, onAuthLost })
 *   onStatus("connecting" | "live" | "down" | "full")
 *   onReady(lastId)
 *   onEvent(event, isReplay)
 *   onAuthLost()                  the login expired or is wrong: sign in again
 * Returns { close() }.
 */
export function connectLive({ token, replay = 30, onStatus, onReady, onEvent, onAuthLost }) {
  let ws = null;
  let stopped = false;
  let attempt = 0;
  let timer = null;
  let watchdog = null;
  let replayLeft = 0;

  const arm = () => {
    clearTimeout(watchdog);
    watchdog = setTimeout(() => ws && ws.close(), SILENCE_MS);
  };

  const open = () => {
    if (stopped) return;
    onStatus("connecting");
    ws = new WebSocket(socketUrl());
    ws.onopen = () => {
      ws.send(JSON.stringify({ type: "auth", token, replay }));
      arm();
    };
    ws.onmessage = (m) => {
      arm();
      let msg;
      try {
        msg = JSON.parse(m.data);
      } catch {
        return;
      }
      if (msg.type === "ready") {
        attempt = 0;
        replayLeft = msg.replay || 0;
        onStatus("live");
        onReady && onReady(msg.last_id);
      } else if (msg.type === "event" && msg.event) {
        const isReplay = replayLeft > 0;
        if (isReplay) replayLeft -= 1;
        onEvent(msg.event, isReplay);
      }
    };
    ws.onclose = (e) => {
      clearTimeout(watchdog);
      if (stopped) return;
      if (e.code === 4401) return onAuthLost && onAuthLost();
      if (e.code === 4429) return onStatus("full");
      onStatus("down");
      attempt += 1;
      timer = setTimeout(open, Math.min(10000, 1000 * attempt));
    };
    ws.onerror = () => {};
  };

  open();
  return {
    close() {
      stopped = true;
      clearTimeout(timer);
      clearTimeout(watchdog);
      if (ws) ws.close();
    },
  };
}
