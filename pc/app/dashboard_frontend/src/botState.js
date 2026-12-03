// Which face the mini-bot shows (plan Section 9.1). Plain functions, no React, tested in tests/botState.test.mjs.
//
// Events from the voice loop arrive in this order for one command:
//   wake -> verified -> heard -> thinking -> action -> speaking -> idle
// The face follows them, with these rules:
//   * Locked wins over everything and stays until the owner's voice is accepted again.
//   * Short states (owner verified, unknown voice) fade back to idle on their own.
//   * A state that never gets its follow-up event (the voice loop was stopped) times out to idle.
//   * "Pi unreachable" only shows while Cole is otherwise idle, so it never hides a conversation.

export const FACES = {
  idle: { label: "Waiting", hint: "Say “Hey Cole”" },
  listening: { label: "Listening", hint: "I'm listening" },
  processing: { label: "Thinking", hint: "Working it out" },
  speaking: { label: "Speaking", hint: "Cole is talking" },
  verified: { label: "Owner recognised", hint: "Voice accepted" },
  unknown: { label: "Unknown voice", hint: "That voice was not recognised" },
  locked: { label: "Locked", hint: "Too many failed attempts. Enter the admin password to unlock" },
  pi_unreachable: { label: "Hardware fault", hint: "Can't reach the Raspberry Pi" },
};

export const TTL_MS = { listening: 12000, processing: 30000, speaking: 30000, verified: 4000, unknown: 5000 };

export function initialState() {
  return { base: "idle", since: 0, locked: false, lastVerified: null, lastHeard: null };
}

const OWNER_ACCEPTED = new Set(["command", "no_speech"]);

/**
 * Apply one event. `replay` events (the history sent when the page connects) only update what is
 * remembered (locked, last check, last heard) and never start an animation.
 */
export function applyEvent(state, ev, now, replay = false) {
  const d = (ev && ev.data) || {};
  const next = { ...state };
  const go = (base) => {
    if (!replay) {
      next.base = base;
      next.since = now;
    }
  };
  switch (ev && ev.type) {
    case "idle":
      go("idle");
      break;
    case "unlocked":                 // Part 21: the admin password unlocked Cole
      next.locked = false;
      go("idle");
      break;
    case "wake":
      go("listening");
      break;
    case "verified": {
      next.lastVerified = { outcome: d.outcome || "", band: d.band || "", ts: ev.ts };
      if (d.band === "skipped") {
        go("listening"); // the voice check is switched off: nobody was recognised, so don't say so
      } else if (d.outcome === "locked") {
        next.locked = true;
        go("idle");
      } else if (OWNER_ACCEPTED.has(d.outcome)) {
        next.locked = false;
        go("verified");
      } else if (d.outcome === "rejected") {
        go("unknown");
      }
      // retry / not_enrolled: no face change (an idle event follows straight away)
      break;
    }
    case "heard":
      next.lastHeard = { text: String(d.text || ""), ts: ev.ts };
      go("processing");
      break;
    case "thinking":
    case "action":
      go("processing");
      break;
    case "speaking":
      go("speaking");
      break;
    default:
      break; // learned / settings / voice / error never change the face
  }
  return next;
}

/** The face to draw right now. `link` is the Pi link state ("CONNECTED", "PI_UNREACHABLE", ...). */
export function faceFor(state, link, now) {
  if (state.locked) return "locked";
  if (state.base !== "idle") {
    const ttl = TTL_MS[state.base];
    if (ttl != null && now - state.since < ttl) return state.base;
  }
  if (link === "PI_UNREACHABLE" || link === "PI_FAULT") return "pi_unreachable";
  return "idle";
}

/** One line under the face. Only the hardware face has two different explanations. */
export function hintFor(face, link) {
  if (face === "pi_unreachable") {
    return link === "PI_FAULT" ? "The Raspberry Pi reports a fault" : FACES.pi_unreachable.hint;
  }
  return FACES[face].hint;
}
