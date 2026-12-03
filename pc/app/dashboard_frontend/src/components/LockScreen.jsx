import { useState } from "react";
import { api } from "../api.js";
import { lockErrorText } from "../lockLogic.js";
import "../lock.css";

// Shown instead of the whole dashboard while Cole is locked: one password box and nothing else.
export default function LockScreen({ onUnlocked }) {
  const [pw, setPw] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e) {
    e.preventDefault();
    if (!pw || busy) return;
    setBusy(true);
    setError("");
    try {
      await api.post("/api/lock/unlock", { password: pw });
      setPw("");
      onUnlocked();
    } catch (err) {
      setError(lockErrorText(err));
      setPw("");
    }
    setBusy(false);
  }

  return (
    <main className="lockscreen" role="dialog" aria-modal="true" aria-label="Locked">
      <form onSubmit={submit}>
        <h1>Locked</h1>
        <input
          type="password" autoFocus autoComplete="current-password" aria-label="Admin password" placeholder="Admin password"
          value={pw} onChange={(e) => setPw(e.target.value)} disabled={busy}
        />
        <button type="submit" disabled={!pw || busy}>{busy ? "Checking" : "Unlock"}</button>
        {error && <p className="lock-error" role="alert">{error}</p>}
      </form>
    </main>
  );
}
