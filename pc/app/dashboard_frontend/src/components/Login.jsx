import { useState } from "react";
import { login, recover } from "../api.js";
import { codeComplete, groupCode, passwordProblem, recoverFailText } from "../credLogic.js";
import "../credentials.css";
import Bot from "./Bot.jsx";

function Recover({ onBack, onLoggedIn }) {
  const [code, setCode] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const problem = next || again ? passwordProblem(next, again) : "";
  const ready = codeComplete(code) && !passwordProblem(next, again);

  async function submit(e) {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      await recover(code, next);
      setNext("");
      setAgain("");
      setCode("");
      setDone(true);
    } catch (err) {
      setError(recoverFailText(err));
    }
    setBusy(false);
  }

  if (done) {
    return (
      <form onSubmit={(e) => { e.preventDefault(); onLoggedIn(); }}>
        <h1>Cole</h1>
        <p className="done" role="status">Your password is changed and you are signed in.</p>
        <p className="notice">The recovery code is now used up. Make a new one under Voice &amp; Security.</p>
        <button type="submit" autoFocus>Continue</button>
      </form>
    );
  }
  return (
    <form onSubmit={submit}>
      <h1>Cole</h1>
      <p className="notice">Use your recovery code to set a new password.</p>
      <label htmlFor="rc">Recovery code</label>
      <input
        id="rc" className="code" autoFocus autoComplete="off" spellCheck="false" placeholder="XXXX-XXXX-XXXX-XXXX-XXXX"
        value={code} onChange={(e) => setCode(groupCode(e.target.value))}
      />
      <label htmlFor="np">New password</label>
      <input id="np" type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} />
      <label htmlFor="np2">New password again</label>
      <input id="np2" type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} />
      {problem && !error && <p className="notice">{problem}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <button type="submit" disabled={!ready || busy}>{busy ? "Checking" : "Set new password"}</button>
      <button type="button" className="linkish" onClick={onBack}>Back to sign in</button>
    </form>
  );
}

export default function Login({ notice, onLoggedIn }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState("password");

  async function submit(e) {
    e.preventDefault();
    if (!password || busy) return;
    setBusy(true);
    setError("");
    try {
      await login(password);
      setPassword("");
      onLoggedIn();
    } catch (err) {
      setError(err.status === 401 ? "That password is wrong." : err.message);
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <div className="login-bot">
        <Bot face="idle" />
      </div>
      {mode === "recover" ? (
        <Recover onBack={() => setMode("password")} onLoggedIn={onLoggedIn} />
      ) : (
        <form onSubmit={submit}>
          <h1>Cole</h1>
          {notice && !error && <p className="notice">{notice}</p>}
          <label htmlFor="pw">Dashboard password</label>
          <input
            id="pw"
            type="password"
            autoComplete="current-password"
            autoFocus
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          {error && <p className="error" role="alert">{error}</p>}
          <button type="submit" disabled={!password || busy}>{busy ? "Signing in" : "Sign in"}</button>
          <button type="button" className="linkish" onClick={() => { setError(""); setMode("recover"); }}>Forgot the password?</button>
        </form>
      )}
    </main>
  );
}
