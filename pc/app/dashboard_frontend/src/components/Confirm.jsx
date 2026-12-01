import { useState } from "react";

/** "Type the words to confirm" for actions that can't be undone. The server checks the same words again. */
export default function Confirm({ phrase, title, detail, action, busy, onConfirm, onCancel }) {
  const [typed, setTyped] = useState("");
  const ok = typed.trim().toLowerCase() === phrase;
  function submit(e) {
    e.preventDefault();
    if (ok && !busy) onConfirm(typed.trim());
  }
  return (
    <form className="confirm" onSubmit={submit}>
      <p className="confirm-title">{title}</p>
      {detail && <p className="muted">{detail}</p>}
      <label>
        <span className="muted">Type </span>
        <b>{phrase}</b>
        <span className="muted"> to confirm</span>
        <input autoFocus value={typed} onChange={(e) => setTyped(e.target.value)} autoComplete="off" spellCheck="false" />
      </label>
      <div className="btns">
        <button type="submit" className="btn danger" disabled={!ok || busy}>{busy ? "Working" : action}</button>
        <button type="button" className="btn ghost" onClick={onCancel} disabled={busy}>Cancel</button>
      </div>
    </form>
  );
}
