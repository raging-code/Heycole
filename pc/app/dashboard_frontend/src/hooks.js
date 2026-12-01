import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { applyEvent, initialState } from "./botState.js";
import { connectLive } from "./live.js";

/** Re-renders every `ms` milliseconds and returns Date.now(), so faces and "x min ago" stay current. */
export function useNow(ms = 500) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

export function useOnline() {
  const [online, setOnline] = useState(typeof navigator === "undefined" ? true : navigator.onLine);
  useEffect(() => {
    const up = () => setOnline(true);
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, []);
  return online;
}

/** The live event stream: connection status, the mini-bot's memory, and the newest events (newest first). */
export function useLive(token, onAuthLost) {
  const [status, setStatus] = useState("connecting");
  const [bot, setBot] = useState(initialState);
  const [events, setEvents] = useState([]);
  const lastId = useRef(0);
  const authLost = useRef(onAuthLost);
  authLost.current = onAuthLost;

  useEffect(() => {
    lastId.current = 0;
    setEvents([]);
    setBot(initialState());
    const conn = connectLive({
      token,
      replay: 30,
      onStatus: setStatus,
      onReady: (id) => {
        if (id < lastId.current) {
          // the history was cleared or replaced: start following again
          lastId.current = 0;
          setEvents([]);
          setBot(initialState());
        }
      },
      onEvent: (ev, isReplay) => {
        if (ev.id <= lastId.current) return; // already seen (a reconnect replays the last few)
        lastId.current = ev.id;
        setBot((s) => applyEvent(s, ev, Date.now(), isReplay));
        setEvents((list) => [ev, ...list].slice(0, 60));
      },
      onAuthLost: () => authLost.current(),
    });
    return () => conn.close();
  }, [token]);

  return { status, bot, events };
}

/**
 * The Pi link and the LED/buzzer state, from the dashboard server (never from the Pi directly).
 * Checked every 5 s while the tab is visible, and again right after an action or error event.
 * Returns null until the first answer.
 */
export function useHardware(events, onAuthLost) {
  const [hw, setHw] = useState(null);
  const busy = useRef(false);
  const authLost = useRef(onAuthLost);
  authLost.current = onAuthLost;

  const load = useCallback(async () => {
    if (busy.current) return; // a dead Pi can take a few seconds to answer: never stack requests
    busy.current = true;
    try {
      setHw(await api.get("/api/hardware"));
    } catch (e) {
      if (e.status === 401) authLost.current();
      else setHw({ configured: true, ok: false, link_state: null, error: e.message });
    } finally {
      busy.current = false;
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(() => {
      if (!document.hidden) load();
    }, 5000);
    return () => clearInterval(t);
  }, [load]);

  const newest = events.find((e) => e.type === "action" || e.type === "error");
  const newestId = newest ? newest.id : 0;
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return undefined;
    }
    const t = setTimeout(load, 400);
    return () => clearTimeout(t);
  }, [newestId, load]);

  return hw;
}

/** Loads a GET endpoint once, and again whenever `refreshKey` changes. { data, error, reload } */
export function useFetch(path, refreshKey = 0, onAuthLost) {
  const [state, setState] = useState({ data: null, error: null });
  const authLost = useRef(onAuthLost);
  authLost.current = onAuthLost;
  const reload = useCallback(async () => {
    try {
      setState({ data: await api.get(path), error: null });
    } catch (e) {
      if (e.status === 401 && authLost.current) authLost.current();
      else setState((s) => ({ data: s.data, error: e.message }));
    }
  }, [path]);
  useEffect(() => {
    reload();
  }, [reload, refreshKey]);
  return { ...state, reload };
}

export function useHash(fallback) {
  const read = () => window.location.hash.replace(/^#\/?/, "") || fallback;
  const [hash, setHash] = useState(read);
  useEffect(() => {
    const on = () => setHash(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return hash;
}
