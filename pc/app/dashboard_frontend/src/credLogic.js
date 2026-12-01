// Rules and wording for the password, recovery code and unlock card (Part 7). Plain functions, tested in tests/credLogic.test.mjs.
// The server checks every value again; these only decide what to show and what to send.
import { timeAgo } from "./format.js";

export const MIN_PASSWORD = 8;
export const MAX_PASSWORD = 200;
export const CODE_LENGTH = 20;

/** Why a new password cannot be used yet, or "" when it can. */
export function passwordProblem(next, repeat, current = "") {
  if (!next) return "Type a new password.";
  if (next.length < MIN_PASSWORD) return `The new password needs at least ${MIN_PASSWORD} characters.`;
  if (next.length > MAX_PASSWORD) return `The new password can be at most ${MAX_PASSWORD} characters.`;
  if (!next.trim()) return "The new password cannot be only spaces.";
  if (current && next === current) return "The new password is the same as the old one.";
  if (repeat !== next) return "The two new passwords are not the same.";
  return "";
}

/** Letters and digits only, upper case: what the server compares. */
export const normalizeCode = (s) => String(s || "").replace(/[^A-Za-z0-9]/g, "").toUpperCase();

export const codeComplete = (s) => normalizeCode(s).length === CODE_LENGTH;

/** Shows what the person typed in groups of four, the way the code was given. */
export function groupCode(s) {
  const n = normalizeCode(s).slice(0, CODE_LENGTH);
  return n.replace(/(.{4})(?=.)/g, "$1-");
}

export function passwordLine(sec, now = Date.now()) {
  if (!sec || !sec.password) return "";
  if (sec.password.source === "saved") {
    return sec.password.updated_at ? `Saved here, changed ${timeAgo(sec.password.updated_at, now)}` : "Saved here";
  }
  return "Still the start-up password (from the server's settings). Change it here to keep your own.";
}

export function recoveryLine(sec, now = Date.now()) {
  const r = sec && sec.recovery_code;
  if (!r) return "";
  if (!r.set) return "No recovery code. Make one so you can get back in if you forget the password.";
  return r.created_at ? `Made ${timeAgo(r.created_at, now)}. It works once.` : "Saved. It works once.";
}

/** A sentence for a failed request from this card. 401 never reaches here (the page signs you out first). */
export function failText(err) {
  if (!err) return "That did not work.";
  if (err.status === 403) return "That password is wrong.";
  if (err.status === 429) return "Too many wrong tries. Wait a minute.";
  return err.message || "That did not work.";
}

export function recoverFailText(err) {
  if (!err) return "That did not work.";
  if (err.status === 401) return "That recovery code is wrong.";
  if (err.status === 429) return "Too many wrong tries. Wait a minute.";
  return err.message || "That did not work.";
}
