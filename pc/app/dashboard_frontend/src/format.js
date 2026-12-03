// Wording for events and states. Plain functions, tested in tests/format.test.mjs.

const DEVICES = { led_1: "LED 1", led_2: "LED 2", led_3: "LED 3", all_leds: "All LEDs", buzzer: "Buzzer" };

export function deviceName(id) {
  return DEVICES[id] || String(id);
}

export function actionName(a) {
  const verb = String(a.action || "").replace(/_/g, " ");
  return `${deviceName(a.device)} ${verb}`.trim();
}

const VOICE_OUTCOMES = {
  command: "Owner recognised",
  no_speech: "Owner recognised, nothing heard",
  rejected: "Voice not recognised",
  locked: "Locked after too many failed attempts",
  retry: "Too short or quiet, try again",
  not_enrolled: "Voice not recognised", // Part 24: same words as a stranger's voice
};

/** One short sentence for an activity event, or null for events that are only state changes. */
export function describe(ev) {
  const d = ev.data || {};
  switch (ev.type) {
    case "wake":
      return "Heard the wake word";
    case "verified":
      return d.band === "skipped" ? "Voice check is off" : VOICE_OUTCOMES[d.outcome] || "Voice checked";
    case "heard":
      return `Heard “${d.text || ""}”`;
    case "action": {
      const list = Array.isArray(d.actions) ? d.actions.map(actionName).filter(Boolean) : [];
      const prefix = d.dry_run ? "Would send" : d.source === "dashboard" ? "Test" : "Sent";
      return list.length ? `${prefix}: ${list.join(", ")}` : String(d.text || "Everything off");
    }
    case "speaking":
      return `Said “${d.text || ""}”`;
    case "learned": {
      const what = { added: "added", edited: "edited", enabled: "switched on", disabled: "switched off", deleted: "deleted" }[d.change];
      if (d.change === "reset") return "All learned commands deleted";
      return what ? `Command ${what}: ${d.phrase || ""}` : "Commands changed";
    }
    case "settings":
      return d.change === "reset" ? "Settings reset" : "Settings changed";
    case "voice": {
      const kind = { enroll: "Voice enrolment", test: "Recognition test", clear: "Voice deleted", job: "Voice job" }[d.change] || "Voice";
      return d.status && d.status !== "done" ? `${kind} ${String(d.status).replace(/_/g, " ")}` : kind;
    }
    case "error":
      return String(d.message || "Something went wrong");
    default:
      return null; // idle, thinking
  }
}

export function timeAgo(ts, now = Date.now()) {
  const s = Math.max(0, Math.round((now - ts * 1000) / 1000));
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  return h < 24 ? `${h} h ago` : `${Math.round(h / 24)} d ago`;
}

export const LINK_TEXT = {
  CONNECTED: "Connected",
  UNKNOWN: "Not checked yet",
  PI_FAULT: "Connected, reports a fault",
  PI_UNREACHABLE: "Unreachable",
};
