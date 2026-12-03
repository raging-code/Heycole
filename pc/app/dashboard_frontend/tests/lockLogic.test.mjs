import assert from "node:assert/strict";
import test from "node:test";
import { applyEvent, initialState } from "../src/botState.js";
import { lockErrorText, nextLocked } from "../src/lockLogic.js";

test("error wording", () => {
  assert.equal(lockErrorText({ status: 403 }), "Wrong password.");
  assert.match(lockErrorText({ status: 429 }), /Too many/);
  assert.match(lockErrorText({ status: 0 }), /Can't reach/);
  assert.equal(lockErrorText({ status: 500, message: "boom" }), "boom");
});

test("a failed poll keeps the last known state", () => {
  assert.equal(nextLocked(true, null), true);
  assert.equal(nextLocked(false, null), false);
  assert.equal(nextLocked(false, { locked: true }), true);
  assert.equal(nextLocked(true, { locked: false }), false);
});

test("the bot stays locked until the password unlock event", () => {
  let s = applyEvent(initialState(), { type: "verified", data: { outcome: "locked" }, ts: 1 }, 1000);
  assert.equal(s.locked, true);
  s = applyEvent(s, { type: "idle", data: {}, ts: 2 }, 2000);
  assert.equal(s.locked, true);
  s = applyEvent(s, { type: "unlocked", data: {}, ts: 3 }, 3000);
  assert.equal(s.locked, false);
});
