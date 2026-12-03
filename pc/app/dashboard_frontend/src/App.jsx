import { useCallback, useState } from "react";
import { getToken, logout } from "./api.js";
import LockScreen from "./components/LockScreen.jsx";
import Login from "./components/Login.jsx";
import { useHardware, useHash, useLive, useNow } from "./hooks.js";
import AiSettings from "./pages/AiSettings.jsx";
import Commands from "./pages/Commands.jsx";
import Overview from "./pages/Overview.jsx";
import System from "./pages/System.jsx";
import Voice from "./pages/Voice.jsx";
import { useLock } from "./useLock.js";
import "./pages.css";
import "./pages12c.css";

const PAGES = [
  { id: "overview", label: "Overview" },
  { id: "voice", label: "Voice & Security" },
  { id: "commands", label: "Learned Commands" },
  { id: "ai", label: "AI Settings" },
  { id: "system", label: "System Settings" },
];

function Shell({ token, onSignOut, onAuthLost }) {
  const live = useLive(token, onAuthLost);
  const hw = useHardware(live.events, onAuthLost);
  const now = useNow(500);
  const hash = useHash("overview");
  const page = PAGES.find((p) => p.id === hash) || PAGES[0];

  return (
    <>
      <header className="top">
        <span className="brand">Cole</span>
        <nav aria-label="Pages">
          {PAGES.map((p) => (
            <a key={p.id} href={`#${p.id}`} aria-current={p.id === page.id ? "page" : undefined}>
              {p.label}
            </a>
          ))}
        </nav>
        <span className={"conn " + live.status} title={live.status === "live" ? "Live" : "Not live"}>
          <i aria-hidden="true" />
          {live.status === "live" ? "Live" : "Offline"}
        </span>
        <button type="button" className="link" onClick={onSignOut}>Sign out</button>
      </header>
      {page.id === "overview" && <Overview live={live} hw={hw} now={now} onAuthLost={onAuthLost} />}
      {page.id === "voice" && <Voice live={live} now={now} onAuthLost={onAuthLost} />}
      {page.id === "commands" && <Commands live={live} hw={hw} onAuthLost={onAuthLost} />}
      {page.id === "ai" && <AiSettings live={live} onAuthLost={onAuthLost} />}
      {page.id === "system" && <System live={live} hw={hw} now={now} onAuthLost={onAuthLost} />}
    </>
  );
}

export default function App() {
  const [token, setTokenState] = useState(getToken());
  const [notice, setNotice] = useState("");

  const signOut = useCallback(() => {
    logout();
    setNotice("");
    setTokenState("");
  }, []);
  const authLost = useCallback(() => {
    logout();
    setNotice("Your login ended. Sign in again.");
    setTokenState("");
  }, []);

  const lock = useLock();                      // Part 21: while locked the page is ONLY a password box
  if (lock.locked) return <LockScreen onUnlocked={lock.refresh} />;
  if (!token) return <Login notice={notice} onLoggedIn={() => setTokenState(getToken())} />;
  return <Shell token={token} onSignOut={signOut} onAuthLost={authLost} />;
}
