import { useEffect, useMemo, useState } from "react";
import { api } from "../api.js";
import ActionEditor from "../components/ActionEditor.jsx";
import Confirm from "../components/Confirm.jsx";
import Switch from "../components/Switch.jsx";
import {
  allowedFrom, CONFIRM_RESET, filterCommands, fromActions, MAX_COMMANDS, nameProblem, newestLearnedId, newRow, rowsProblem,
  sortCommands, summary, toActions, usedText,
} from "../commandsLogic.js";
import { useFetch } from "../hooks.js";

const enc = (p) => encodeURIComponent(p);

export default function Commands({ live, hw, onAuthLost }) {
  const allowed = useMemo(() => allowedFrom(hw), [hw]);
  const list = useFetch("/api/commands", newestLearnedId(live.events), onAuthLost);
  const [query, setQuery] = useState("");
  const [name, setName] = useState("");
  const [rows, setRows] = useState(() => [newRow(allowed)]);
  const [editing, setEditing] = useState(null); // { phrase, rows }
  const [deleting, setDeleting] = useState("");
  const [resetting, setResetting] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState({ bad: false, text: "" });

  useEffect(() => {
    document.title = "Learned Commands · Cole";
  }, []);

  const items = sortCommands((list.data && list.data.items) || []);
  const shown = filterCommands(items, query);
  const full = items.length >= MAX_COMMANDS;

  /** Runs one change, then reloads the list and shows the result. Returns true when it worked. */
  async function run(fn, okText) {
    setBusy(true);
    setMsg({ bad: false, text: "" });
    try {
      await fn();
      setMsg({ bad: false, text: okText });
      await list.reload();
      return true;
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setMsg({ bad: true, text: e.message });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(e) {
    e.preventDefault();
    const problem = nameProblem(name) || (name.trim() ? rowsProblem(rows) : "Give the command a name.");
    if (problem) return setMsg({ bad: true, text: problem });
    const ok = await run(() => api.post("/api/commands", { phrase: name.trim(), actions: toActions(rows) }), `Added “${name.trim()}”.`);
    if (ok) {
      setName("");
      setRows([newRow(allowed)]);
    }
  }

  async function save() {
    const problem = rowsProblem(editing.rows);
    if (problem) return setMsg({ bad: true, text: problem });
    const ok = await run(() => api.put(`/api/commands/${enc(editing.phrase)}`, { actions: toActions(editing.rows) }), `Saved “${editing.phrase}”.`);
    if (ok) setEditing(null);
  }

  const hint = nameProblem(name);

  return (
    <main className="page">
      <h1>Learned Commands</h1>
      <p className="muted lead">
        Phrases you teach Cole. You can also teach by voice: “Hey Cole, when I say party mode, blink all the lights and beep”.
      </p>

      {msg.text && <p className={"result" + (msg.bad ? " bad" : "")} role={msg.bad ? "alert" : "status"}>{msg.text}</p>}

      <section className="card">
        <h2>Add a command</h2>
        <form className="addform" onSubmit={add}>
          <label className="field">
            <span className="muted">Name (what you say)</span>
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={80} placeholder="party mode" disabled={busy || full} autoComplete="off" />
          </label>
          {hint && <p className="warn">{hint}</p>}
          <span className="muted">What it does</span>
          <ActionEditor rows={rows} onChange={setRows} allowed={allowed} disabled={busy || full} />
          <div className="btns">
            <button type="submit" className="btn primary" disabled={busy || full || !name.trim()}>Add command</button>
            {full && <span className="warn">The limit is {MAX_COMMANDS} commands. Delete one first.</span>}
          </div>
        </form>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Your commands <span className="muted count">{items.length} of {MAX_COMMANDS}</span></h2>
          {items.length > 8 && (
            <input type="search" className="search" placeholder="Search" aria-label="Search commands" value={query} onChange={(e) => setQuery(e.target.value)} />
          )}
        </div>

        {!list.data ? (
          <p className="muted">{list.error || "Loading"}</p>
        ) : items.length === 0 ? (
          <p className="muted">Nothing learned yet. Add one above, or say “Hey Cole, learn …”.</p>
        ) : shown.length === 0 ? (
          <p className="muted">No command matches “{query}”.</p>
        ) : (
          <ul className="cmds">
            {shown.map((c) => (
              <li key={c.phrase} className={c.enabled ? "" : "off"}>
                <div className="cmd-main">
                  <b>{c.display || c.phrase}</b>
                  <span className="cmd-sum">{summary(c.actions)}</span>
                  <span className="muted cmd-used">{c.enabled ? usedText(c.use_count) : `Off · ${usedText(c.use_count)}`}</span>
                </div>
                <div className="cmd-side">
                  <Switch on={c.enabled} label={`${c.enabled ? "Switch off" : "Switch on"} ${c.display || c.phrase}`} disabled={busy}
                    onChange={(on) => run(() => api.patch(`/api/commands/${enc(c.phrase)}`, { enabled: on }), `“${c.phrase}” is now ${on ? "on" : "off"}.`)} />
                  <button type="button" className="btn ghost small" disabled={busy} onClick={() => { setDeleting(""); setEditing({ phrase: c.phrase, rows: fromActions(c.actions) }); }}>Edit</button>
                  <button type="button" className="btn ghost small danger-text" disabled={busy} onClick={() => { setEditing(null); setDeleting(c.phrase); }}>Delete</button>
                </div>

                {editing && editing.phrase === c.phrase && (
                  <div className="cmd-panel">
                    <ActionEditor rows={editing.rows} onChange={(r) => setEditing({ ...editing, rows: r })} allowed={allowed} disabled={busy} />
                    <div className="btns">
                      <button type="button" className="btn primary" disabled={busy} onClick={save}>Save</button>
                      <button type="button" className="btn ghost" disabled={busy} onClick={() => setEditing(null)}>Cancel</button>
                    </div>
                  </div>
                )}
                {deleting === c.phrase && (
                  <div className="cmd-panel">
                    <p>Delete “{c.display || c.phrase}”? This can't be undone.</p>
                    <div className="btns">
                      <button type="button" className="btn danger" disabled={busy}
                        onClick={async () => { if (await run(() => api.del(`/api/commands/${enc(c.phrase)}`), `Deleted “${c.phrase}”.`)) setDeleting(""); }}>
                        Delete
                      </button>
                      <button type="button" className="btn ghost" disabled={busy} onClick={() => setDeleting("")}>Keep it</button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      {items.length > 0 && (
        <section className="card">
          <h2>Delete all learned commands</h2>
          <p className="muted">Your voice, settings, history and wake word are not touched.</p>
          {resetting ? (
            <Confirm
              phrase={CONFIRM_RESET}
              title="Delete every learned command?"
              action="Delete all"
              busy={busy}
              onConfirm={async (typed) => { if (await run(() => api.post("/api/commands/reset", { confirm: typed }), "All learned commands deleted.")) setResetting(false); }}
              onCancel={() => setResetting(false)}
            />
          ) : (
            <div className="btns">
              <button type="button" className="btn ghost danger-text" disabled={busy} onClick={() => setResetting(true)}>Delete all…</button>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
