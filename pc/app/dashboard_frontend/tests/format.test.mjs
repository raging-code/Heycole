import test from "node:test";
import assert from "node:assert/strict";
import { describe, actionName, timeAgo, deviceName } from "../src/format.js";

test("action wording", () => {
  assert.equal(actionName({ device: "led_1", action: "on" }), "LED 1 on");
  assert.equal(actionName({ device: "all_leds", action: "blink_all" }), "All LEDs blink all");
  assert.equal(deviceName("weird"), "weird");
});

test("describe", () => {
  assert.equal(describe({ type: "idle" }), null);
  assert.equal(describe({ type: "thinking" }), null);
  assert.equal(describe({ type: "heard", data: { text: "party mode" } }), "Heard “party mode”");
  assert.equal(describe({ type: "verified", data: { outcome: "rejected" } }), "Voice not recognised");
  assert.equal(describe({ type: "verified", data: { outcome: "command", band: "skipped" } }), "Voice check is off");
  assert.equal(
    describe({ type: "action", data: { actions: [{ device: "led_1", action: "on" }, { device: "buzzer", action: "beep" }] } }),
    "Sent: LED 1 on, Buzzer beep"
  );
  assert.equal(describe({ type: "action", data: { actions: [{ device: "led_1", action: "on" }], source: "dashboard" } }), "Test: LED 1 on");
  assert.equal(describe({ type: "action", data: { actions: [], text: "Dashboard: everything off" } }), "Dashboard: everything off");
  assert.equal(describe({ type: "learned", data: { change: "added", phrase: "party mode" } }), "Command added: party mode");
  assert.equal(describe({ type: "learned", data: { change: "reset", count: 3 } }), "All learned commands deleted");
  assert.equal(describe({ type: "voice", data: { change: "enroll", status: "started" } }), "Voice enrolment started");
  assert.equal(describe({ type: "voice", data: { change: "test", status: "done" } }), "Recognition test");
  assert.equal(describe({ type: "error", data: { message: "Pi down" } }), "Pi down");
  assert.equal(describe({ type: "heard" }), "Heard “”");
});

test("timeAgo", () => {
  const now = 1_000_000_000;
  assert.equal(timeAgo(now / 1000 - 1, now), "just now");
  assert.equal(timeAgo(now / 1000 - 30, now), "30 s ago");
  assert.equal(timeAgo(now / 1000 - 300, now), "5 min ago");
  assert.equal(timeAgo(now / 1000 - 7200, now), "2 h ago");
  assert.equal(timeAgo(now / 1000 + 100, now), "just now");
});
