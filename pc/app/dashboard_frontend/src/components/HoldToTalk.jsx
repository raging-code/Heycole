import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import "../ptt.css";

// Hold-to-talk (Part 18). The page only reports "button down / up" to the server; the PC's own microphone does
// the listening (python -m app.interpreter listen). While held, the page repeats "down" every BEAT_MS, so a closed
// tab or a lost connection ends the recording by itself on the server after about 1.5 s.
const BEAT_MS = 400;
const READY_POLL_MS = 3000;

export default function HoldToTalk({ onAuthLost }) {
  const [held, setHeld] = useState(false);
  const [ready, setReady] = useState(null); // null = not known yet
  const [error, setError] = useState("");
  const heldRef = useRef(false);
  const beat = useRef(0);
  const chain = useRef(Promise.resolve()); // requests go out in order: "up" can never overtake "down"
  const authLost = useRef(onAuthLost);
  authLost.current = onAuthLost;

  const send = useCallback((down) => {
    chain.current = chain.current.then(async () => {
      try {
        const r = await api.post("/api/ptt", { down });
        setReady(!!r.ready);
        setError(r.ok === false ? "Could not reach the voice loop." : "");
      } catch (e) {
        if (e.status === 401 && authLost.current) authLost.current();
        else setError(e.message || "The request failed.");
      }
    });
  }, []);

  const stop = useCallback(() => {
    if (!heldRef.current) return;
    heldRef.current = false;
    clearInterval(beat.current);
    setHeld(false);
    send(false);
  }, [send]);

  const start = useCallback(() => {
    if (heldRef.current) return;
    heldRef.current = true;
    setHeld(true);
    send(true);
    clearInterval(beat.current);
    beat.current = setInterval(() => send(true), BEAT_MS);
  }, [send]);

  // Whether the voice loop is running: check now and then while the button is not in use.
  useEffect(() => {
    let alive = true;
    const check = async () => {
      if (heldRef.current) return;
      try {
        const r = await api.get("/api/ptt");
        if (alive) setReady(!!r.ready);
      } catch (e) {
        if (!alive) return;
        if (e.status === 401 && authLost.current) authLost.current();
        else setReady(null);
      }
    };
    check();
    const t = setInterval(check, READY_POLL_MS);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, []);

  // Never leave the button "down" behind: leaving the tab, losing focus or leaving the page lets go.
  useEffect(() => {
    const letGo = () => stop();
    const hidden = () => document.hidden && stop();
    window.addEventListener("blur", letGo);
    document.addEventListener("visibilitychange", hidden);
    return () => {
      window.removeEventListener("blur", letGo);
      document.removeEventListener("visibilitychange", hidden);
      stop();
    };
  }, [stop]);

  const onPointerDown = (e) => {
    if (e.button !== undefined && e.button !== 0) return;
    try {
      e.currentTarget.setPointerCapture(e.pointerId);
    } catch {
      /* not every browser/pointer supports capture */
    }
    start();
  };
  const onKeyDown = (e) => {
    if ((e.key === " " || e.key === "Enter") && !e.repeat) {
      e.preventDefault();
      start();
    }
  };
  const onKeyUp = (e) => {
    if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      stop();
    }
  };

  const note =
    error ||
    (ready === false
      ? "The voice loop is not running. Start it with: python -m app.interpreter listen"
      : held
        ? "Speak now, let go when you are done"
        : "Hold the button and speak. No need to say “Hey Cole”.");

  return (
    <div className="ptt">
      <button
        type="button"
        className={"ptt-btn" + (held ? " is-held" : "")}
        aria-pressed={held}
        disabled={ready === false}
        onPointerDown={onPointerDown}
        onPointerUp={stop}
        onPointerCancel={stop}
        onLostPointerCapture={stop}
        onKeyDown={onKeyDown}
        onKeyUp={onKeyUp}
        onBlur={stop}
        onContextMenu={(e) => e.preventDefault()}
      >
        {held ? "Listening…" : "Hold to talk"}
      </button>
      <p className={"ptt-note" + (error || ready === false ? " warn" : " muted")}>{note}</p>
    </div>
  );
}
