import { useEffect, useState } from "react";
import { api } from "../api.js";
import Switch from "../components/Switch.jsx";
import { useFetch } from "../hooks.js";
import {
  changes, defaultText, draftFrom, hasChanges, rateText, RATE_MAX, RATE_MIN, testResultText, trialBody, voiceOptions, volumeText,
  VOLUME_MAX, VOLUME_MIN,
} from "../settingsLogic.js";

function Field({ label, tag, children, onDefault, defaultLabel }) {
  return (
    <div className="setting">
      <div className="setting-head">
        <span className="setting-label">{label}</span>
        {tag && (
          <span className="tag">
            Changed
            <button type="button" className="link small" onClick={onDefault}>Use default ({defaultLabel})</button>
          </span>
        )}
      </div>
      {children}
    </div>
  );
}

export default function AiSettings({ live, onAuthLost }) {
  const newest = live.events.find((e) => e.type === "settings");
  const settings = useFetch("/api/settings", newest ? newest.id : 0, onAuthLost);
  const voices = useFetch("/api/tts/voices", 0, onAuthLost);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState("");
  const [msg, setMsg] = useState({ bad: false, text: "" });
  const [note, setNote] = useState("");

  useEffect(() => {
    document.title = "AI Settings · Cole";
  }, []);

  const view = settings.data && settings.data.tts;
  useEffect(() => {
    if (view && draft === null) setDraft(draftFrom(view.values));
  }, [view, draft]);

  const installed = voices.data ? voices.data.voices : [];
  const listed = installed.length > 0;
  const dirty = !!view && !!draft && hasChanges(draft, view.values);

  async function call(kind, fn, okText) {
    setBusy(kind);
    setMsg({ bad: false, text: "" });
    try {
      const r = await fn();
      if (okText !== undefined) setMsg({ bad: false, text: okText(r) });
      return r;
    } catch (e) {
      if (e.status === 401) onAuthLost();
      else setMsg({ bad: true, text: e.message });
      return null;
    } finally {
      setBusy("");
    }
  }

  async function save() {
    const r = await call("save", () => api.put("/api/settings/tts", changes(draft, view.values)), () => "Saved.");
    if (r) {
      setNote(r.applies || "");
      setDraft(draftFrom(r.tts.values));
      settings.reload();
    }
  }

  async function useDefault(field) {
    const r = await call("save", () => api.put("/api/settings/tts", { [field]: null }), () => "Back to the default.");
    if (r) {
      setNote(r.applies || "");
      setDraft((d) => ({ ...d, [field]: r.tts.values[field] }));
      settings.reload();
    }
  }

  const hear = () => call("hear", () => api.post("/api/tts/test", trialBody(draft)), testResultText);
  const custom = (f) => !!view && view.customised.includes(f);

  return (
    <main className="page">
      <h1>AI Settings</h1>

      <section className="card">
        <h2>Speaking voice</h2>
        {!view || !draft ? (
          <p className="muted">{settings.error || "Loading"}</p>
        ) : (
          <>
            <Field label="Voice" tag={custom("voice")} defaultLabel={defaultText("voice", view.defaults)} onDefault={() => useDefault("voice")}>
              {listed ? (
                <select aria-label="Voice" value={draft.voice} disabled={!!busy} onChange={(e) => setDraft({ ...draft, voice: e.target.value })}>
                  {voiceOptions(installed, draft.voice).map((o) => (
                    <option key={o.value} value={o.value}>{o.label}</option>
                  ))}
                </select>
              ) : (
                <>
                  <input aria-label="Voice" value={draft.voice} maxLength={60} placeholder="Windows default" disabled={!!busy}
                    onChange={(e) => setDraft({ ...draft, voice: e.target.value })} />
                  <p className="muted small">
                    {voices.data && voices.data.supported === false
                      ? "The list of voices only works on Windows. Part of a voice name is enough, for example zira."
                      : "No installed voices were found. Part of a voice name is enough, for example zira."}
                  </p>
                </>
              )}
            </Field>

            <Field label={`Speed: ${rateText(draft.rate)}`} tag={custom("rate")} defaultLabel={defaultText("rate", view.defaults)} onDefault={() => useDefault("rate")}>
              <input type="range" aria-label="Speed" min={RATE_MIN} max={RATE_MAX} step={1} value={draft.rate} disabled={!!busy}
                onChange={(e) => setDraft({ ...draft, rate: Number(e.target.value) })} />
            </Field>

            <Field label={`Volume: ${volumeText(draft.volume)}`} tag={custom("volume")} defaultLabel={defaultText("volume", view.defaults)} onDefault={() => useDefault("volume")}>
              <input type="range" aria-label="Volume" min={VOLUME_MIN} max={VOLUME_MAX} step={5} value={draft.volume} disabled={!!busy}
                onChange={(e) => setDraft({ ...draft, volume: Number(e.target.value) })} />
            </Field>

            <Field label="Speak replies out loud" tag={custom("enabled")} defaultLabel={defaultText("enabled", view.defaults)} onDefault={() => useDefault("enabled")}>
              <div className="inline">
                <Switch on={draft.enabled} label="Speak replies out loud" disabled={!!busy} onChange={(on) => setDraft({ ...draft, enabled: on })} />
                <span className="muted">{draft.enabled ? "On" : "Off: replies are only printed"}</span>
              </div>
            </Field>

            <div className="btns">
              <button type="button" className="btn primary" disabled={!dirty || !!busy} onClick={save}>{busy === "save" ? "Saving" : "Save"}</button>
              <button type="button" className="btn" disabled={!!busy} onClick={hear}>{busy === "hear" ? "Speaking" : "Hear it"}</button>
              <button type="button" className="btn ghost" disabled={!dirty || !!busy} onClick={() => setDraft(draftFrom(view.values))}>Undo changes</button>
            </div>
            <p className="muted small tip">“Hear it” plays what is on screen on this PC, even if it is not saved and even if speech is switched off.</p>
            {msg.text && <p className={"result" + (msg.bad ? " bad" : "")} role={msg.bad ? "alert" : "status"}>{msg.text}</p>}
            {note && <p className="muted">{note}</p>}
          </>
        )}
      </section>

      <section className="card">
        <h2>Language</h2>
        <p className="muted">Choosing a language is not available in the dashboard yet.</p>
      </section>

      <section className="card">
        <h2>Conversation memory</h2>
        <p className="muted">Not available yet. There is no memory service, so there is nothing to show or clear.</p>
      </section>
    </main>
  );
}
