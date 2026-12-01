// Rules and wording for the Learned Commands page. Plain functions, tested in tests/commandsLogic.test.mjs.
// The server is the real judge of every name and action; these only give an early, friendly hint.
import { actionName, deviceName } from "./format.js";

export const MAX_COMMANDS = 50;
export const MAX_NAME_CHARS = 40;
export const MAX_NAME_WORDS = 6;
export const MIN_NAME_CHARS = 3;
export const MAX_ROWS = 8;
export const CONFIRM_RESET = "reset commands";

// The same list the server's allowlist holds (pc/app/validator/allowlist.py). Used until the server's own list arrives.
export const FALLBACK_ALLOWED = {
  led_1: ["blink", "off", "on", "toggle"],
  led_2: ["blink", "off", "on", "toggle"],
  led_3: ["blink", "off", "on", "toggle"],
  all_leds: ["all_off", "all_on", "blink_all"],
  buzzer: ["beep", "repeated_beep", "siren", "stop"],
};

/** The allowed devices and actions: the server's list when the page has it, else the built-in copy. */
export function allowedFrom(hw) {
  const a = hw && hw.allowed;
  if (a && typeof a === "object" && Object.keys(a).length) return a;
  return FALLBACK_ALLOWED;
}

export function actionWord(action) {
  return String(action || "").replace(/_/g, " ");
}

export { deviceName };

/** "LED 1 on, Buzzer beep" */
export function summary(actions) {
  const list = Array.isArray(actions) ? actions.map(actionName).filter(Boolean) : [];
  return list.length ? list.join(", ") : "Does nothing";
}

/** A hint about a new command's name, or "" when it looks fine (or is still empty). */
export function nameProblem(text) {
  const t = String(text || "").trim().replace(/\s+/g, " ");
  if (!t) return "";
  if (t.length < MIN_NAME_CHARS) return "That name is too short. Use a word or two.";
  if (t.length > MAX_NAME_CHARS) return `That name is too long. Use at most ${MAX_NAME_CHARS} characters.`;
  if (t.split(" ").length > MAX_NAME_WORDS) return `That name is too long. Use at most ${MAX_NAME_WORDS} words.`;
  return "";
}

export function newRow(allowed) {
  const device = Object.keys(allowed)[0] || "";
  return { device, action: (allowed[device] || [])[0] || "" };
}

/** Change the device of a row; the action falls back to that device's first action when the old one doesn't exist there. */
export function withDevice(row, device, allowed) {
  const list = allowed[device] || [];
  return { device, action: list.includes(row.action) ? row.action : list[0] || "" };
}

export function rowsProblem(rows) {
  if (!rows.length) return "Add at least one action.";
  if (rows.length > MAX_ROWS) return `At most ${MAX_ROWS} actions.`;
  if (rows.some((r) => !r.device || !r.action)) return "Pick a device and an action for every row.";
  return "";
}

export const toActions = (rows) => rows.map((r) => ({ device: r.device, action: r.action }));
export const fromActions = (actions) => (Array.isArray(actions) ? actions.map((a) => ({ device: a.device, action: a.action })) : []);

/** Alphabetical by name; the server already returns them this way, but a page must not depend on it. */
export function sortCommands(items) {
  return [...items].sort((a, b) => String(a.phrase).localeCompare(String(b.phrase)));
}

export function filterCommands(items, query) {
  const q = String(query || "").trim().toLowerCase();
  if (!q) return items;
  return items.filter((c) => `${c.phrase} ${c.display || ""} ${summary(c.actions)}`.toLowerCase().includes(q));
}

export function usedText(n) {
  return !n ? "Not used yet" : n === 1 ? "Used once" : `Used ${n} times`;
}

/** The newest "learned" event id in the live list (newest first), so the page can reload when Cole learns something by voice. */
export function newestLearnedId(events) {
  const e = (events || []).find((x) => x.type === "learned");
  return e ? e.id : 0;
}
