import test from "node:test";
import assert from "node:assert/strict";
import { initialState, applyEvent, faceFor, hintFor, TTL_MS, FACES } from "../src/botState.js";

const ev = (type, data = {}, ts = 1) => ({ id: 1, ts, type, data });
const run = (events, now = 1000, replay = false) => events.reduce((s, e) => applyEvent(s, e, now, replay), initialState());

test("starts idle", () => {
  assert.equal(faceFor(initialState(), "CONNECTED", 0), "idle");
});

test("a normal command walks through the faces", () => {
  let s = initialState();
  const steps = [
    [ev("wake"), "listening"],
    [ev("verified", { outcome: "command", band: "accepted" }), "verified"],
    [ev("heard", { text: "party mode" }), "processing"],
    [ev("thinking"), "processing"],
    [ev("action", { actions: [] }), "processing"],
    [ev("speaking", { text: "ok" }), "speaking"],
    [ev("idle"), "idle"],
  ];
  for (const [e, face] of steps) {
    s = applyEvent(s, e, 100);
    assert.equal(faceFor(s, "CONNECTED", 100), face, e.type);
  }
  assert.equal(s.lastHeard.text, "party mode");
});

test("an unknown voice shows a warning, then fades", () => {
  const s = run([ev("wake"), ev("verified", { outcome: "rejected", band: "failed" })], 1000);
  assert.equal(faceFor(s, "CONNECTED", 1000), "unknown");
  assert.equal(faceFor(s, "CONNECTED", 1000 + TTL_MS.unknown), "idle");
});

test("locked wins over everything and stays until the owner is accepted", () => {
  let s = run([ev("wake"), ev("verified", { outcome: "locked", band: "failed" }), ev("idle")], 1000);
  assert.equal(faceFor(s, "CONNECTED", 999999), "locked");
  assert.equal(faceFor(s, "PI_UNREACHABLE", 999999), "locked");
  s = applyEvent(s, ev("wake"), 2000);
  assert.equal(faceFor(s, "CONNECTED", 2000), "locked");
  s = applyEvent(s, ev("verified", { outcome: "command", band: "accepted" }), 3000);
  assert.equal(s.locked, false);
  assert.equal(faceFor(s, "CONNECTED", 3000), "verified");
});

test("retry and not-enrolled do not change the face", () => {
  for (const outcome of ["retry", "not_enrolled"]) {
    const s = run([ev("wake"), ev("verified", { outcome, band: "very_low" })], 500);
    assert.equal(faceFor(s, "CONNECTED", 500), "listening");
  }
});

test("owner recognised but nothing heard still counts as recognised", () => {
  const s = run([ev("wake"), ev("verified", { outcome: "no_speech", band: "accepted" })], 500);
  assert.equal(faceFor(s, "CONNECTED", 500), "verified");
});

test("voice check switched off goes straight on listening", () => {
  const s = run([ev("wake"), ev("verified", { outcome: "command", band: "skipped" })], 500);
  assert.equal(faceFor(s, "CONNECTED", 500), "listening");
});

test("pi unreachable only shows when otherwise idle", () => {
  assert.equal(faceFor(initialState(), "PI_UNREACHABLE", 0), "pi_unreachable");
  assert.equal(faceFor(initialState(), "PI_FAULT", 0), "pi_unreachable");
  const talking = run([ev("speaking", { text: "hi" })], 100);
  assert.equal(faceFor(talking, "PI_UNREACHABLE", 100), "speaking");
  assert.equal(faceFor(talking, "PI_UNREACHABLE", 100 + TTL_MS.speaking), "pi_unreachable");
});

test("a state with no follow-up times out", () => {
  const s = run([ev("wake")], 0);
  assert.equal(faceFor(s, "CONNECTED", TTL_MS.listening - 1), "listening");
  assert.equal(faceFor(s, "CONNECTED", TTL_MS.listening), "idle");
});

test("replayed history updates memory but never animates", () => {
  const s = run([ev("wake"), ev("heard", { text: "hello" }), ev("speaking", { text: "hi" })], 1000, true);
  assert.equal(faceFor(s, "CONNECTED", 1000), "idle");
  assert.equal(s.lastHeard.text, "hello");
  const locked = run([ev("verified", { outcome: "locked", band: "failed" })], 1000, true);
  assert.equal(faceFor(locked, "CONNECTED", 1000), "locked");
});

test("replay: a later accepted voice unlocks", () => {
  const s = run([ev("verified", { outcome: "locked" }), ev("verified", { outcome: "command" })], 1000, true);
  assert.equal(s.locked, false);
});

test("events that are not about the voice loop never change the face", () => {
  for (const type of ["learned", "settings", "voice", "error"]) {
    const s = run([ev("wake"), ev(type, { message: "x" })], 100);
    assert.equal(faceFor(s, "CONNECTED", 100), "listening", type);
  }
});

test("junk events do not throw", () => {
  const s = applyEvent(initialState(), null, 0);
  assert.equal(faceFor(s, null, 0), "idle");
  assert.equal(faceFor(applyEvent(s, { type: "heard" }, 0), null, 0), "processing");
});

test("every face has a label and a hint", () => {
  for (const [name, f] of Object.entries(FACES)) {
    assert.ok(f.label && f.hint, name);
    assert.ok(hintFor(name, "PI_FAULT"));
  }
  assert.notEqual(hintFor("pi_unreachable", "PI_FAULT"), hintFor("pi_unreachable", "PI_UNREACHABLE"));
});
