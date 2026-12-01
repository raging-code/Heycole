import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api.js";
import { isRunning } from "./voiceJob.js";

/**
 * Follows the voice job (enrol or recognition test) on the server. While a job runs it asks for progress once a
 * second, never stacking requests. Calls onDone() once when a running job ends (for any reason).
 *   const { job, busy, error, start, cancel, adopt } = useVoiceJob({ onAuthLost, onDone });
 */
export function useVoiceJob({ onAuthLost, onDone }) {
  const [job, setJob] = useState({ status: "idle" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const authLost = useRef(onAuthLost);
  authLost.current = onAuthLost;
  const done = useRef(onDone);
  done.current = onDone;
  const wasRunning = useRef(false);
  const polling = useRef(false);

  const fail = useCallback((e) => {
    if (e.status === 401) authLost.current && authLost.current();
    else setError(e.message);
  }, []);

  /** Take the job the page loaded. An older job never replaces a newer one. */
  const adopt = useCallback((incoming) => {
    if (!incoming) return;
    setJob((cur) => (cur.id && incoming.id && incoming.id < cur.id ? cur : incoming));
  }, []);

  const running = isRunning(job);
  useEffect(() => {
    if (wasRunning.current && !running && done.current) done.current();
    wasRunning.current = running;
  }, [running]);

  useEffect(() => {
    if (!running) return undefined;
    const t = setInterval(async () => {
      if (polling.current || document.hidden) return;
      polling.current = true;
      try {
        const r = await api.get("/api/voice/job");
        setJob(r.job);
      } catch (e) {
        fail(e);
      } finally {
        polling.current = false;
      }
    }, 1000);
    return () => clearInterval(t);
  }, [running, fail]);

  const start = useCallback(
    async (path, body) => {
      setError("");
      setBusy(true);
      try {
        const r = await api.post(path, body);
        setJob(r.job);
      } catch (e) {
        fail(e);
      } finally {
        setBusy(false);
      }
    },
    [fail]
  );

  const cancel = useCallback(async () => {
    setError("");
    try {
      const r = await api.post("/api/voice/job/cancel", {});
      setJob(r.job);
    } catch (e) {
      fail(e);
    }
  }, [fail]);

  return { job, busy, error, start, cancel, adopt };
}
