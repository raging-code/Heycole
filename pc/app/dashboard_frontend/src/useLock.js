// Polls GET /api/lock (no login needed) so the lock screen appears by itself, signed in or not.
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { nextLocked } from "./lockLogic.js";

const POLL_MS = 1500;

export function useLock() {
  const [locked, setLocked] = useState(false);
  const alive = useRef(true);

  const refresh = useCallback(async () => {
    let poll = null;
    try {
      poll = await api.get("/api/lock");
    } catch {
      /* the server is not reachable right now: keep the last known state */
    }
    if (alive.current) setLocked((prev) => nextLocked(prev, poll));
  }, []);

  useEffect(() => {
    alive.current = true;
    refresh();
    const timer = setInterval(refresh, POLL_MS);
    return () => {
      alive.current = false;
      clearInterval(timer);
    };
  }, [refresh]);

  return { locked, refresh };
}
