import test from "node:test";
import assert from "node:assert/strict";
import {
  changes, DB_LABELS, defaultText, draftFrom, fileText, hardwareResultText, hasChanges, logPath, piCheckText, rateText, sizeText,
  testResultText, trialBody, voiceOptions, voiceText, volumeText, wakeModelText,
} from "../src/settingsLogic.js";

test("speaking voice wording", () => {
  assert.equal(rateText(0), "Normal");
  assert.equal(rateText(3), "Faster (+3)");
  assert.equal(rateText(-2), "Slower (-2)");
  assert.equal(rateText(undefined), "–");
  assert.equal(volumeText(80), "80%");
  assert.equal(volumeText(null), "–");
  assert.equal(voiceText(""), "Windows default");
  assert.equal(voiceText("Zira"), "Zira");
  const d = { voice: "", rate: 2, volume: 90, enabled: false };
  assert.deepEqual(["voice", "rate", "volume", "enabled"].map((f) => defaultText(f, d)), ["Windows default", "Faster (+2)", "90%", "Off"]);
  assert.equal(defaultText("voice", null), "Windows default");
});

test("draft and changes", () => {
  const values = { voice: "zira", rate: 1, volume: 80, enabled: true };
  const d = draftFrom(values);
  assert.deepEqual(d, values);
  assert.deepEqual(changes(d, values), {});
  assert.equal(hasChanges(d, values), false);
  assert.deepEqual(changes({ ...d, rate: 4, enabled: false }, values), { rate: 4, enabled: false });
  assert.deepEqual(changes({ ...d, voice: "" }, values), { voice: "" });
  assert.equal(hasChanges({ ...d, volume: 70 }, values), true);
  assert.deepEqual(draftFrom(null), { voice: "", rate: 0, volume: 100, enabled: true });
  assert.deepEqual(changes(null, values), {});
  assert.deepEqual(trialBody({ voice: "x", rate: 1, volume: 2, enabled: false }), { voice: "x", rate: 1, volume: 2 });
});

test("voice picker options", () => {
  assert.deepEqual(voiceOptions([], ""), [{ value: "", label: "Windows default" }]);
  assert.deepEqual(voiceOptions(["A", "B"], "B").map((o) => o.value), ["", "A", "B"]);
  const o = voiceOptions(["A"], "zira");
  assert.deepEqual(o[o.length - 1], { value: "zira", label: "zira (saved name)" });
  assert.equal(voiceOptions(undefined, "").length, 1);
});

test("speech test result", () => {
  assert.equal(testResultText({ spoke: true, backend: "pywin32" }), "Played on this PC.");
  assert.match(testResultText({ spoke: false, backend: "print" }), /No speech engine/);
  assert.match(testResultText({ spoke: false, backend: null }), /nothing was spoken/);
  assert.equal(testResultText(null), "");
});

test("diagnostics wording", () => {
  assert.equal(sizeText(512), "512 B");
  assert.equal(sizeText(24 * 1024), "24 KB");
  assert.equal(sizeText(3.5 * 1024 * 1024), "3.5 MB");
  assert.equal(sizeText(null), "");
  assert.equal(fileText({ exists: true, size_bytes: 2048 }), "Present, 2 KB");
  assert.equal(fileText({ exists: true, size_bytes: null }), "Present");
  assert.equal(fileText({ exists: false, size_bytes: null }), "Not created yet");
  assert.equal(fileText({ exists: null }), "Unknown");
  assert.equal(fileText(undefined), "Unknown");
  assert.deepEqual(DB_LABELS.map((x) => x[0]), ["commands", "activity", "voice_auth", "system"]);
  assert.equal(piCheckText({ configured: true, healthy: true, latency_ms: 12.5 }), "Answering, 12.5 ms");
  assert.equal(piCheckText({ configured: true, healthy: false, link_state: "PI_UNREACHABLE" }), "Not answering (Unreachable)");
  assert.equal(piCheckText({ configured: true, healthy: false, link_state: null }), "Not answering");
  assert.equal(piCheckText({ configured: false, error: "PI_HOST is not set" }), "PI_HOST is not set");
  assert.equal(piCheckText({ configured: false }), "Not set up");
  assert.equal(piCheckText(null), "");
  assert.equal(wakeModelText({ error: null, custom_model_present: true }), "Your own model");
  assert.match(wakeModelText({ error: null, custom_model_present: false, using_placeholder: true, placeholder_model: "hey_jarvis" }), /Placeholder \(hey_jarvis\)/);
  assert.equal(wakeModelText({ error: null, custom_model_present: false, using_placeholder: false }), "No model found");
  assert.equal(wakeModelText({ error: "bad yaml" }), "");
});

test("hardware test result and log paths", () => {
  assert.equal(hardwareResultText({ ok: true }), "Done.");
  assert.equal(hardwareResultText({ ok: false, summary: "I can't reach the hardware controller right now." }), "I can't reach the hardware controller right now.");
  assert.equal(hardwareResultText({ ok: false, summary: "Something went wrong with the hardware.", maybe_executed: true }),
    "Something went wrong with the hardware. It may have run anyway.");
  assert.equal(hardwareResultText({ ok: false }), "That did not work.");
  assert.equal(hardwareResultText(null), "");
  assert.equal(logPath("", 0), "/api/activity?limit=30");
  assert.equal(logPath("error", 0), "/api/activity?limit=30&type=error");
  assert.equal(logPath("error", 120), "/api/activity?limit=30&type=error&before_id=120");
  assert.equal(logPath("", 55), "/api/activity?limit=30&before_id=55");
});
