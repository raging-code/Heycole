import test from "node:test";
import assert from "node:assert/strict";
import {
  FALLBACK_ALLOWED, allowedFrom, filterCommands, fromActions, nameProblem, newestLearnedId, newRow, rowsProblem,
  sortCommands, summary, toActions, usedText, withDevice,
} from "../src/commandsLogic.js";

test("allowed list: the server's when it has one", () => {
  assert.equal(allowedFrom(null), FALLBACK_ALLOWED);
  assert.equal(allowedFrom({ allowed: {} }), FALLBACK_ALLOWED);
  const mine = { led_1: ["on"] };
  assert.equal(allowedFrom({ allowed: mine }), mine);
});

test("name hints", () => {
  assert.equal(nameProblem(""), "");
  assert.equal(nameProblem("   "), "");
  assert.equal(nameProblem("ab"), "That name is too short. Use a word or two.");
  assert.equal(nameProblem("party mode"), "");
  assert.match(nameProblem("one two three four five six seven"), /at most 6 words/);
  assert.match(nameProblem("x".repeat(41)), /at most 40 characters/);
  assert.equal(nameProblem("  party   mode "), "");
});

test("action rows", () => {
  const a = FALLBACK_ALLOWED;
  assert.deepEqual(newRow(a), { device: "led_1", action: "blink" });
  assert.deepEqual(withDevice({ device: "led_1", action: "on" }, "led_2", a), { device: "led_2", action: "on" });
  assert.deepEqual(withDevice({ device: "led_1", action: "on" }, "buzzer", a), { device: "buzzer", action: "beep" });
  assert.deepEqual(withDevice({ device: "led_1", action: "on" }, "nope", a), { device: "nope", action: "" });
  assert.equal(rowsProblem([]), "Add at least one action.");
  assert.equal(rowsProblem([{ device: "led_1", action: "" }]), "Pick a device and an action for every row.");
  assert.equal(rowsProblem([{ device: "led_1", action: "on" }]), "");
  assert.equal(rowsProblem(Array(9).fill({ device: "led_1", action: "on" })), "At most 8 actions.");
  assert.deepEqual(toActions([{ device: "led_1", action: "on", extra: 1 }]), [{ device: "led_1", action: "on" }]);
  assert.deepEqual(fromActions([{ device: "buzzer", action: "beep", x: 1 }]), [{ device: "buzzer", action: "beep" }]);
  assert.deepEqual(fromActions(null), []);
});

test("wording", () => {
  assert.equal(summary([{ device: "all_leds", action: "blink_all" }, { device: "buzzer", action: "beep" }]), "All LEDs blink all, Buzzer beep");
  assert.equal(summary([]), "Does nothing");
  assert.equal(usedText(0), "Not used yet");
  assert.equal(usedText(1), "Used once");
  assert.equal(usedText(7), "Used 7 times");
});

test("sort, filter, newest learned event", () => {
  const items = [
    { phrase: "zebra", display: "Zebra", actions: [{ device: "buzzer", action: "siren" }] },
    { phrase: "alpha", display: "Alpha", actions: [{ device: "led_1", action: "on" }] },
  ];
  assert.deepEqual(sortCommands(items).map((c) => c.phrase), ["alpha", "zebra"]);
  assert.equal(items[0].phrase, "zebra"); // the original list is not changed
  assert.equal(filterCommands(items, "").length, 2);
  assert.deepEqual(filterCommands(items, "SIREN").map((c) => c.phrase), ["zebra"]);
  assert.deepEqual(filterCommands(items, "alp").map((c) => c.phrase), ["alpha"]);
  assert.equal(filterCommands(items, "nothing").length, 0);
  assert.equal(newestLearnedId([{ id: 9, type: "heard" }, { id: 7, type: "learned" }, { id: 3, type: "learned" }]), 7);
  assert.equal(newestLearnedId([]), 0);
  assert.equal(newestLearnedId(undefined), 0);
});
