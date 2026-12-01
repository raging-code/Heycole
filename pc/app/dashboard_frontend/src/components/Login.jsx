import { useState } from "react";
import { login } from "../api.js";
import Bot from "./Bot.jsx";

export default function Login({ notice, onLoggedIn }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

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
      </form>
    </main>
  );
}
