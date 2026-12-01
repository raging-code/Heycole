import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { failText, passwordLine, passwordProblem, recoveryLine } from "../credLogic.js";
import { useFetch } from "../hooks.js";
import "../credentials.css";

function Line({ label, children }) {
  return (
    <div className="row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

/** Runs one request from this card: one at a time, a message afterwards, and a lost login signs you out. */
function useAction(onAuthLost) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ bad: false, text: "" });
  async function run(fn, okText) {
    if (busy) return null;
    setBusy(true);
    setMsg({ bad: false, text: "" });
    try {
      const r = await fn();
      setMsg({ bad: false, text: okText ? okText(r) : "" });
      return r;
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setMsg({ bad: true, text: failText(e) });
      return null;
    } finally {
      setBusy(false);
    }
  }
  return { busy, msg, run, clear: () => setMsg({ bad: false, text: "" }) };
}

function Result({ msg }) {
  return msg.text ? <p className={msg.bad ? "result bad" : "result"} role="status">{msg.text}</p> : null;
}

function ChangePassword({ onAuthLost, onDone }) {
  const act = useAction(onAuthLost);
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const problem = next || again ? passwordProblem(next, again, cur) : "";
  const ready = !!cur && !passwordProblem(next, again, cur);

  async function submit(e) {
    e.preventDefault();
    if (!ready) return;
    const r = await act.run(() => api.post("/api/security/password", { current: cur, new: next }), (x) => x.note || "Password changed.");
    if (r) {
      setCur("");
      setNext("");
      setAgain("");
      onDone();
    }
  }
  return (
    <details>
      <summary>Change the password</summary>
      <form onSubmit={submit}>
        <label className="field"><span className="muted">Current password</span>
          <input type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} />
        </label>
        <label className="field"><span className="muted">New password</span>
          <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
        </label>
        <label className="field"><span className="muted">New password again</span>
          <input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
        </label>
        <p className="problem" aria-live="polite">{problem}</p>
        <button type="submit" className="btn primary" disabled={!ready || act.busy}>{act.busy ? "Saving" : "Change password"}</button>
        <Result msg={act.msg} />
      </form>
    </details>
  );
}

function RecoveryCode({ sec, onAuthLost, onDone }) {
  const act = useAction(onAuthLost);
  const [pw, setPw] = useState("");
  const [code, setCode] = useState("");
  const [copied, setCopied] = useState(false);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;           // set again on purpose: React's development mode mounts, unmounts and mounts once more
    return () => { mounted.current = false; };
  }, []);

  async function submit(e) {
    e.preventDefault();
    if (!pw) return;
    const r = await act.run(() => api.post("/api/security/recovery-code", { password: pw }));
    if (r && mounted.current) {
      setCode(r.code);
      setPw("");
      onDone();
    }
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }
  const has = !!(sec && sec.recovery_code && sec.recovery_code.set);
  return (
    <details open={!!code}>
      <summary>Make a recovery code</summary>
      {code ? (
        <div className="codebox" role="alert">
          <p><b>Write this down now.</b> It is shown only once. It works one time, and it replaces any older code.</p>
          <code>{code}</code>
          <div className="btns">
            <button type="button" className="btn small" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
            <button type="button" className="btn primary small" onClick={() => { setCode(""); setCopied(false); }}>I have saved it</button>
          </div>
        </div>
      ) : (
        <form onSubmit={submit}>
          <p className="muted">
            {has ? "Making a new code stops the old one from working." : "If you forget the password, this code lets you set a new one."}{" "}
            The sign-in page has a link for it. Keep it somewhere that is not on this PC.
          </p>
          <label className="field"><span className="muted">Your password, to make a code</span>
            <input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
          </label>
          <button type="submit" className="btn" disabled={!pw || act.busy}>{act.busy ? "Making" : has ? "Make a new code" : "Make a code"}</button>
          <Result msg={act.msg} />
        </form>
      )}
    </details>
  );
}

function Unlock({ onAuthLost }) {
  const act = useAction(onAuthLost);
  const [pw, setPw] = useState("");
  async function submit(e) {
    e.preventDefault();
    if (!pw) return;
    const r = await act.run(() => api.post("/api/security/unlock", { password: pw }), (x) => x.note || "Asked to unlock.");
    if (r) setPw("");
  }
  return (
    <details>
      <summary>Unlock Cole</summary>
      <form onSubmit={submit}>
        <p className="muted">
          After too many failed voice checks Cole locks and ignores commands until the owner voice is accepted again. You can also unlock with your password.
        </p>
        <label className="field"><span className="muted">Your password</span>
          <input type="password" autoComplete="current-password" value={pw} onChange={(e) => setPw(e.target.value)} />
        </label>
        <button type="submit" className="btn" disabled={!pw || act.busy}>{act.busy ? "Asking" : "Unlock"}</button>
        <Result msg={act.msg} />
      </form>
    </details>
  );
}

export default function Credentials({ onAuthLost }) {
  const sec = useFetch("/api/security", 0, onAuthLost);
  const s = sec.data;
  return (
    <section className="card cred">
      <h2>Password and recovery code</h2>
      {sec.error && !s && <p className="result bad">{sec.error}</p>}
      {s && (
        <dl>
          <Line label="Password">{passwordLine(s)}</Line>
          <Line label="Recovery code">{recoveryLine(s)}</Line>
        </dl>
      )}
      {s && (
        <>
          <ChangePassword onAuthLost={onAuthLost} onDone={sec.reload} />
          <RecoveryCode sec={s} onAuthLost={onAuthLost} onDone={sec.reload} />
          <Unlock onAuthLost={onAuthLost} />
        </>
      )}
    </section>
  );
}
