// Lock screen rules (Part 21). Plain functions, tested in tests/lockLogic.test.mjs.

/** What to tell the person when the unlock request fails. */
export function lockErrorText(err) {
  const s = err && err.status;
  if (s === 403) return "Wrong password.";
  if (s === 429) return "Too many attempts. Wait a minute.";
  if (s === 0) return "Can't reach the dashboard server.";
  return (err && err.message) || "The unlock failed.";
}

/** The next lock state after a poll: a failed poll (null) keeps what we knew. */
export function nextLocked(previous, poll) {
  if (poll && typeof poll.locked === "boolean") return poll.locked;
  return previous;
}
