// Rules and wording for the AI Settings and System Settings pages. Plain functions, tested in tests/settingsLogic.test.mjs.
// The server checks every value again; these only decide what to show and what to send.
import { LINK_TEXT } from "./format.js";

export const CONFIRM_SETTINGS_RESET = "reset settings";
export const RATE_MIN = -10;
export const RATE_MAX = 10;
export const VOLUME_MIN = 0;
export const VOLUME_MAX = 100;
export const TTS_FIELDS = ["voice", "rate", "volume", "enabled"];

export function rateText(n) {
  if (typeof n !== "number") return "–";
  if (n === 0) return "Normal";
  return n > 0 ? `Faster (+${n})` : `Slower (${n})`;
}

export const volumeText = (n) => (typeof n === "number" ? `${n}%` : "–");

export function voiceText(v) {
  return v ? v : "Windows default";
}

/** What to show for a yaml default value of a speaking-voice field. */
export function defaultText(field, defaults) {
  const d = defaults ? defaults[field] : undefined;
  if (field === "voice") return voiceText(d);
  if (field === "rate") return rateText(d);
  if (field === "volume") return volumeText(d);
  if (field === "enabled") return d ? "On" : "Off";
  return "–";
}

export function draftFrom(values) {
  const v = values || {};
  return { voice: v.voice ?? "", rate: v.rate ?? 0, volume: v.volume ?? 100, enabled: v.enabled !== false };
}

/** Only the fields whose draft differs from what is in effect. {} when nothing changed. */
export function changes(draft, values) {
  const out = {};
  if (!draft || !values) return out;
  for (const f of TTS_FIELDS) if (draft[f] !== values[f]) out[f] = draft[f];
  return out;
}

export const hasChanges = (draft, values) => Object.keys(changes(draft, values)).length > 0;

/** Options for the voice picker: the Windows default, every installed voice, and the saved one if it is not installed. */
export function voiceOptions(installed, current) {
  const names = Array.isArray(installed) ? installed : [];
  const out = [{ value: "", label: "Windows default" }, ...names.map((n) => ({ value: n, label: n }))];
  if (current && !names.includes(current)) out.push({ value: current, label: `${current} (saved name)` });
  return out;
}

/** The values to try in a speech test (never saved). */
export const trialBody = (draft) => ({ voice: draft.voice, rate: draft.rate, volume: draft.volume });

export function testResultText(res) {
  if (!res) return "";
  if (res.spoke) return "Played on this PC.";
  if (res.backend === "print") return "No speech engine was found, so nothing was spoken. Speaking works on Windows.";
  return "The test ran, but nothing was spoken.";
}

// ---------------------------------------------------------------- System Settings
export function sizeText(bytes) {
  if (typeof bytes !== "number" || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/** A database file: present (with size), not created yet, or unknown. No path is ever involved. */
export function fileText(info) {
  if (!info || info.exists === null || info.exists === undefined) return "Unknown";
  if (!info.exists) return "Not created yet";
  const s = sizeText(info.size_bytes);
  return s ? `Present, ${s}` : "Present";
}

export const DB_LABELS = [
  ["commands", "Learned commands"],
  ["activity", "Activity history"],
  ["voice_auth", "Owner voice"],
  ["system", "Saved settings"],
];

export function piCheckText(pi) {
  if (!pi) return "";
  if (!pi.configured) return pi.error || "Not set up";
  if (pi.healthy) return typeof pi.latency_ms === "number" ? `Answering, ${pi.latency_ms} ms` : "Answering";
  const state = pi.link_state ? LINK_TEXT[pi.link_state] || pi.link_state : "";
  return state ? `Not answering (${state})` : "Not answering";
}

export function wakeModelText(w) {
  if (!w || w.error) return "";
  if (w.custom_model_present) return "Your own model";
  if (w.using_placeholder) return `Placeholder (${w.placeholder_model}), until your own model is trained`;
  return "No model found";
}

/** One line for a hardware test result from POST /api/hardware/action or /safe-off. */
export function hardwareResultText(res) {
  if (!res) return "";
  if (res.ok) return "Done.";
  const why = res.summary || res.message || "That did not work.";
  return res.maybe_executed ? `${why} It may have run anyway.` : why;
}

export const LOG_FILTERS = [
  { id: "", label: "Everything" },
  { id: "error", label: "Errors" },
  { id: "action", label: "Hardware actions" },
  { id: "verified", label: "Voice checks" },
  { id: "learned", label: "Command changes" },
  { id: "settings", label: "Settings changes" },
  { id: "voice", label: "Voice changes" },
];

export const LOG_PAGE = 30;

export function logPath(filter, beforeId) {
  let q = `/api/activity?limit=${LOG_PAGE}`;
  if (filter) q += `&type=${encodeURIComponent(filter)}`;
  if (beforeId) q += `&before_id=${beforeId}`;
  return q;
}
