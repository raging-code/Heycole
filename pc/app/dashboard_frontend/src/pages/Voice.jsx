import { useEffect, useState } from "react";
import { api } from "../api.js";
import Confirm from "../components/Confirm.jsx";
import { describe, timeAgo } from "../format.js";
import { useFetch } from "../hooks.js";
import { useVoiceJob } from "../useVoiceJob.js";
import {
  attemptText, CONFIRM_CLEAR, CONFIRM_REENROLL, enrolledText, enrollScoreLine, fmt, hasJob, isRunning, jobTitle, outcome,
  progress, stepText,
} from "../voiceJob.js";

function Setting({ label, children }) {
  return (
    <div className="row">
      <dt>{label}</dt>
      <dd>{children}</dd>
    </div>
  );
}

function JobPanel({ job, onCancel, onDismiss }) {
  const running = isRunning(job);
  const report = job.report;
  const result = outcome(job);
  const bad = job.status === "failed" || (job.kind === "enroll" && job.status === "done" && !job.saved);
  const partial = job.kind === "test" && job.status === "done" && !!report && report.accepted < report.attempts;
  return (
    <section className="card job" aria-live="polite">
      <h2>{jobTitle(job)}</h2>
      {running && (
        <>
          <p className="step muted">{stepText(job)}</p>
          {job.prompt && <p className="prompt">{job.prompt}</p>}
          <div className="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={Math.round(progress(job) * 100)}>
            <i style={{ width: `${Math.round(progress(job) * 100)}%` }} />
          </div>
        </>
      )}
      {job.kind === "test" && Array.isArray(job.samples) && job.samples.length > 0 && (
        <ol className="attempts">
          {job.samples.map((s, i) => (
            <li key={i} className={s.accepted ? "ok" : "no"}>
              <span className="muted">Attempt {i + 1}</span> {attemptText(s)}
            </li>
          ))}
        </ol>
      )}
      {job.kind === "enroll" && report && <p className="muted">{enrollScoreLine(report)}</p>}
      {job.kind === "enroll" && report && report.suggested_threshold != null && (
        <p className="muted">Suggested acceptance threshold: {fmt(report.suggested_threshold)}. It was not applied.</p>
      )}
      {job.kind === "enroll" && report && Array.isArray(report.warnings) && report.warnings.map((w, i) => (
        <p key={i} className="warn">{w}</p>
      ))}
      {!running && result && <p className={bad ? "result bad" : partial ? "result warn" : "result"}>{result}</p>}
      {Array.isArray(job.log) && job.log.length > 0 && (
        <details className="log" open={running}>
          <summary>Details</summary>
          <ul>
            {job.log.slice(-8).map((l, i) => (
              <li key={i}>{l.trim()}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="btns">
        {running ? (
          <button type="button" className="btn" disabled={job.step === "stopping"} onClick={onCancel}>
            {job.step === "stopping" ? "Stopping" : "Stop"}
          </button>
        ) : (
          <button type="button" className="btn ghost" onClick={onDismiss}>Dismiss</button>
        )}
      </div>
    </section>
  );
}

function SecurityLog({ live, now, onAuthLost }) {
  const newest = live.events.find((e) => e.type === "verified" || e.type === "voice");
  const key = newest ? newest.id : 0;
  const checks = useFetch("/api/activity?type=verified&limit=15", key, onAuthLost);
  const jobs = useFetch("/api/activity?type=voice&limit=15", key, onAuthLost);
  const rows = [...((checks.data && checks.data.items) || []), ...((jobs.data && jobs.data.items) || [])]
    .sort((a, b) => b.id - a.id)
    .map((e) => ({ e, text: describe(e) }))
    .filter((x) => x.text)
    .slice(0, 12);
  const error = checks.error || jobs.error;
  return (
    <section className="card">
      <h2>Security log</h2>
      {rows.length === 0 ? (
        <p className="muted">{error && !checks.data && !jobs.data ? error : "No voice checks or voice changes yet."}</p>
      ) : (
        <ul className="plainlist">
          {rows.map(({ e, text }) => (
            <li key={e.id} className={e.data && (e.data.outcome === "locked" || e.data.outcome === "rejected") ? "is-error" : ""}>
              <span className="when">{timeAgo(e.ts, now)}</span>
              <span>{text}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

export default function Voice({ live, now, onAuthLost }) {
  const [refresh, setRefresh] = useState(0);
  const state = useFetch("/api/voice", refresh, onAuthLost);
  const jobs = useVoiceJob({ onAuthLost, onDone: () => setRefresh((n) => n + 1) });
  const [confirm, setConfirm] = useState(null); // "enroll" | "clear" | null
  const [attempts, setAttempts] = useState(5);
  const [dismissed, setDismissed] = useState(0);
  const [clearBusy, setClearBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [problem, setProblem] = useState("");

  useEffect(() => {
    document.title = "Voice & Security · Cole";
  }, []);
  const { adopt } = jobs;
  useEffect(() => {
    if (state.data && state.data.job) adopt(state.data.job);
  }, [state.data, adopt]);

  const v = state.data && state.data.voice;
  const job = jobs.job;
  const running = isRunning(job);
  const showJob = hasJob(job) && job.id !== dismissed;
  const locked = running || jobs.busy || clearBusy;
  const noModel = !!v && v.configured && !v.model_downloaded;

  function beginEnroll() {
    setNotice("");
    if (v && v.enrolled) setConfirm("enroll");
    else jobs.start("/api/voice/enroll", {});
  }
  function enrol(typed) {
    setConfirm(null);
    jobs.start("/api/voice/enroll", { confirm: typed });
  }
  async function clearVoice(typed) {
    setClearBusy(true);
    setProblem("");
    try {
      const r = await api.post("/api/voice/clear", { confirm: typed });
      setConfirm(null);
      setNotice(`Voice deleted. ${r.note || ""}`.trim());
      setRefresh((n) => n + 1);
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setProblem(e.message);
    } finally {
      setClearBusy(false);
    }
  }

  return (
    <main className="page">
      <h1>Voice &amp; Security</h1>

      <section className="card">
        <h2>Owner voice</h2>
        {!v ? (
          <p className="muted">{state.error || "Checking"}</p>
        ) : (
          <dl>
            <Setting label="Status">{enrolledText(v)}</Setting>
            <Setting label="Speaker model">
              {!v.configured ? "–" : v.model_downloaded ? "Downloaded" : <span className="warn">Not downloaded</span>}
            </Setting>
          </dl>
        )}
        {noModel && (
          <p className="warn">The speaker model is missing. On the PC run: <code>python -m app.verification download</code></p>
        )}
        <p className="muted tip">
          These buttons use the PC's microphone. Stop the voice loop (<code>listen</code>) first, because both would use the same
          microphone. After a new enrolment, start <code>listen</code> again so it uses the new voice.
        </p>
        {notice && <p className="result">{notice}</p>}
        {(jobs.error || problem) && <p className="result bad" role="alert">{jobs.error || problem}</p>}

        <div className="btns">
          <button type="button" className="btn primary" disabled={locked || !v || !v.configured || noModel} onClick={beginEnroll}>
            {v && v.enrolled ? "Re-enrol voice" : "Enrol voice"}
          </button>
          <label className="inline">
            <span className="muted">Test with</span>
            <select value={attempts} disabled={locked} onChange={(e) => setAttempts(Number(e.target.value))}>
              {[3, 5, 8, 10].map((n) => (
                <option key={n} value={n}>{n} attempts</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn" disabled={locked || !v || !v.enrolled || noModel}
            onClick={() => { setNotice(""); jobs.start("/api/voice/test", { attempts }); }}>
            Test recognition
          </button>
          <button type="button" className="btn ghost danger-text" disabled={locked || !v || !v.enrolled} onClick={() => { setNotice(""); setConfirm("clear"); }}>
            Delete voice
          </button>
        </div>

        {confirm === "enroll" && (
          <Confirm
            phrase={CONFIRM_REENROLL}
            title="Replace your saved voice?"
            detail="Your old voice stays in use until the new one is saved. If you stop, or the samples don't match, nothing is changed."
            action="Start re-enrolment"
            busy={jobs.busy}
            onConfirm={enrol}
            onCancel={() => setConfirm(null)}
          />
        )}
        {confirm === "clear" && (
          <Confirm
            phrase={CONFIRM_CLEAR}
            title="Delete your saved voice?"
            detail="Cole will not be able to check who is speaking until you enrol again. Commands, settings and history are not touched."
            action="Delete voice"
            busy={clearBusy}
            onConfirm={clearVoice}
            onCancel={() => setConfirm(null)}
          />
        )}
      </section>

      {showJob && <JobPanel job={job} onCancel={jobs.cancel} onDismiss={() => setDismissed(job.id)} />}

      <section className="card">
        <h2>Security settings</h2>
        <p className="muted">Read-only here.</p>
        {v && v.configured ? (
          <dl>
            <Setting label="Acceptance threshold">{fmt(v.acceptance_threshold)}</Setting>
            <Setting label="Failed attempts before lock">{v.consecutive_failures_to_lock}</Setting>
            <Setting label="Shortest recording">{v.min_audio_seconds} s</Setting>
            <Setting label="Enrolment sentences">{v.enrollment_samples}</Setting>
          </dl>
        ) : (
          <p className="muted">Not available.</p>
        )}
      </section>

      <SecurityLog live={live} now={now} onAuthLost={onAuthLost} />

      <section className="card">
        <h2>Password and recovery code</h2>
        <p className="muted">Not available yet. They need the recovery credentials part of the plan, which was skipped.</p>
      </section>
    </main>
  );
}
