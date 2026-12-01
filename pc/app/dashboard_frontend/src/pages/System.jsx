import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import Confirm from "../components/Confirm.jsx";
import { allowedFrom, actionWord, deviceName } from "../commandsLogic.js";
import { describe, timeAgo } from "../format.js";
import { useFetch } from "../hooks.js";
import {
  CONFIRM_SETTINGS_RESET, DB_LABELS, fileText, hardwareResultText, LOG_FILTERS, logPath, piCheckText, wakeModelText,
} from "../settingsLogic.js";

function Row({ label, children }) {
  return (
    <div className="row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

// ---------------------------------------------------------------- hardware tests
function HardwareTests({ hw, onAuthLost }) {
  const allowed = useMemo(() => allowedFrom(hw), [hw]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ bad: false, text: "" });
  const notSetUp = !!hw && hw.configured === false;

  async function run(fn) {
    setBusy(true);
    setMsg({ bad: false, text: "" });
    try {
      const r = await fn();
      setMsg({ bad: !r.ok, text: hardwareResultText(r) });
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setMsg({ bad: true, text: e.message });
    } finally {
      setBusy(false);
    }
  }

  const pi = hw && hw.pi_state;
  return (
    <section className="card">
      <h2>Hardware tests</h2>
      <p className="muted">Each button sends one action to the Raspberry Pi, through the same safety check Cole uses.</p>
      {notSetUp && <p className="warn">The Pi is not set up ({hw.message || "no address in system.yaml"}).</p>}
      {pi && pi.leds && (
        <p className="hw hwline">
          {["led_1", "led_2", "led_3"].map((id, i) => (
            <span key={id} className="hw-item">
              <i className={"led" + (pi.leds[id] ? " on" : "")} aria-hidden="true" />
              LED {i + 1} {pi.leds[id] ? "on" : "off"}
            </span>
          ))}
          <span className="hw-item">
            <i className={"led" + (pi.buzzer_active ? " on" : "")} aria-hidden="true" />
            Buzzer {pi.buzzer_active ? "sounding" : "quiet"}
          </span>
        </p>
      )}
      <div className="devices">
        {Object.keys(allowed).map((d) => (
          <div className="device" key={d}>
            <span className="device-name">{deviceName(d)}</span>
            <span className="device-btns">
              {allowed[d].map((a) => (
                <button key={a} type="button" className="btn small" disabled={busy || notSetUp}
                  onClick={() => run(() => api.post("/api/hardware/action", { device: d, action: a }))}>
                  {actionWord(a)}
                </button>
              ))}
            </span>
          </div>
        ))}
      </div>
      <div className="btns">
        <button type="button" className="btn danger" disabled={busy || notSetUp} onClick={() => run(() => api.post("/api/hardware/safe-off", {}))}>
          Everything off
        </button>
      </div>
      {msg.text && <p className={"result" + (msg.bad ? " bad" : "")} role={msg.bad ? "alert" : "status"}>{msg.text}</p>}
    </section>
  );
}

// ---------------------------------------------------------------- diagnostics
function Diagnostics({ onAuthLost }) {
  const [run, setRun] = useState(0);
  const d = useFetch("/api/diagnostics", run, onAuthLost);
  const data = d.data;
  return (
    <section className="card">
      <div className="card-head">
        <h2>Diagnostics</h2>
        <button type="button" className="btn small" onClick={() => setRun((n) => n + 1)}>Check again</button>
      </div>
      {!data ? (
        <p className="muted">{d.error || "Checking"}</p>
      ) : (
        <dl>
          <Row label="Raspberry Pi">
            <span className={data.pi.configured && !data.pi.healthy ? "warn" : ""}>{piCheckText(data.pi)}</span>
          </Row>
          {DB_LABELS.map(([key, label]) => (
            <Row key={key} label={label}>{fileText(data.databases[key])}</Row>
          ))}
          <Row label="Speaker model">
            {data.models.speaker_model_downloaded === null ? "Unknown" : data.models.speaker_model_downloaded ? "Downloaded" : <span className="warn">Not downloaded</span>}
          </Row>
          <Row label="This PC">{data.pc.os}, Python {data.pc.python}</Row>
        </dl>
      )}
      {d.error && data && <p className="result bad">{d.error}</p>}
    </section>
  );
}

// ---------------------------------------------------------------- wake word
function WakeWord({ onAuthLost }) {
  const s = useFetch("/api/settings", 0, onAuthLost);
  const w = s.data && s.data.wakeword;
  return (
    <section className="card">
      <h2>Wake word</h2>
      <p className="muted">Read-only. The wake word is trained with the scripts in <code>docs/WAKEWORD_TRAINING.md</code>, not from here.</p>
      {!w ? (
        <p className="muted">{s.error || "Loading"}</p>
      ) : w.error ? (
        <p className="warn">{w.error}</p>
      ) : (
        <dl>
          <Row label="Phrase">{w.phrase}</Row>
          <Row label="Model">{wakeModelText(w)}</Row>
          <Row label="Sensitivity threshold">{w.threshold}</Row>
          <Row label="Pause after a detection">{w.cooldown_seconds} s</Row>
        </dl>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- logs
function Logs({ live, now, onAuthLost }) {
  const [filter, setFilter] = useState("");
  const [items, setItems] = useState(null);
  const [next, setNext] = useState(null);
  const [pages, setPages] = useState(1);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const newest = live.events.length ? live.events[0].id : 0;

  const load = useCallback(
    async (before) => {
      setLoading(true);
      setError("");
      try {
        const r = await api.get(logPath(filter, before));
        setItems((cur) => (before && cur ? [...cur, ...r.items] : r.items));
        setNext(r.next_before_id);
        setPages((n) => (before ? n + 1 : 1));
      } catch (e) {
        if (e.status === 401) onAuthLost();
        else setError(e.message);
      } finally {
        setLoading(false);
      }
    },
    [filter, onAuthLost]
  );

  // a new filter, or a new event while only the first page is shown, loads the first page again
  const firstPageOnly = pages === 1;
  useEffect(() => {
    if (firstPageOnly || items === null) load(0);
  }, [filter, newest]); // eslint-disable-line react-hooks/exhaustive-deps

  const rows = (items || []).map((e) => ({ e, text: describe(e) })).filter((x) => x.text);
  return (
    <section className="card">
      <div className="card-head">
        <h2>Logs</h2>
        <select aria-label="Show" value={filter} onChange={(e) => { setPages(1); setItems(null); setFilter(e.target.value); }}>
          {LOG_FILTERS.map((f) => (
            <option key={f.id} value={f.id}>{f.label}</option>
          ))}
        </select>
      </div>
      {items === null ? (
        <p className="muted">{error || "Loading"}</p>
      ) : rows.length === 0 ? (
        <p className="muted">Nothing to show.</p>
      ) : (
        <ul className="plainlist">
          {rows.map(({ e, text }) => (
            <li key={e.id} className={e.type === "error" ? "is-error" : ""}>
              <span className="when" title={new Date(e.ts * 1000).toLocaleString()}>{timeAgo(e.ts, now)}</span>
              <span>{text}</span>
            </li>
          ))}
        </ul>
      )}
      {error && items !== null && <p className="result bad">{error}</p>}
      {next && (
        <div className="btns">
          <button type="button" className="btn" disabled={loading} onClick={() => load(next)}>{loading ? "Loading" : "Show older"}</button>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- reset
function ResetSettings({ onAuthLost }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ bad: false, text: "" });
  async function reset(typed) {
    setBusy(true);
    try {
      const r = await api.post("/api/settings/reset", { confirm: typed });
      setOpen(false);
      setMsg({ bad: false, text: r.reset ? `Forgot ${r.reset} saved setting${r.reset === 1 ? "" : "s"}. The defaults from system.yaml are back.` : "There were no saved settings." });
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setMsg({ bad: true, text: e.message });
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="card">
      <h2>Reset saved settings</h2>
      <p className="muted">Forgets what you changed in AI Settings. Your voice, commands, history and wake word are not touched.</p>
      {open ? (
        <Confirm phrase={CONFIRM_SETTINGS_RESET} title="Forget every saved setting?" action="Reset settings" busy={busy} onConfirm={reset} onCancel={() => setOpen(false)} />
      ) : (
        <div className="btns">
          <button type="button" className="btn ghost danger-text" onClick={() => { setMsg({ bad: false, text: "" }); setOpen(true); }}>Reset…</button>
        </div>
      )}
      {msg.text && <p className={"result" + (msg.bad ? " bad" : "")} role={msg.bad ? "alert" : "status"}>{msg.text}</p>}
    </section>
  );
}

export default function System({ live, hw, now, onAuthLost }) {
  useEffect(() => {
    document.title = "System Settings · Cole";
  }, []);
  return (
    <main className="page">
      <h1>System Settings</h1>
      <HardwareTests hw={hw} onAuthLost={onAuthLost} />
      <Diagnostics onAuthLost={onAuthLost} />
      <WakeWord onAuthLost={onAuthLost} />
      <Logs live={live} now={now} onAuthLost={onAuthLost} />
      <ResetSettings onAuthLost={onAuthLost} />
      <section className="card">
        <h2>Not available yet</h2>
        <p className="muted">Buzzer length and factory reset are not built. Password and recovery code need the credentials part, which was skipped.</p>
      </section>
    </main>
  );
}
