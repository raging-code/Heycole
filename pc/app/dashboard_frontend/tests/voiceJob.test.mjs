import test from "node:test";
import assert from "node:assert/strict";
import {
  attemptText, enrolledText, enrollScoreLine, hasJob, isRunning, jobTitle, outcome, progress, stepText, testSummary,
} from "../src/voiceJob.js";

test("running and idle", () => {
  assert.equal(isRunning({ status: "running" }), true);
  assert.equal(isRunning({ status: "done" }), false);
  assert.equal(isRunning(null), false);
  assert.equal(hasJob({ status: "idle" }), false);
  assert.equal(hasJob({ status: "failed" }), true);
  assert.equal(hasJob(undefined), false);
});

test("step wording", () => {
  assert.equal(stepText({ step: "recording", n: 3, total: 5 }), "Sentence 3 of 5");
  assert.equal(stepText({ step: "listening", n: 2, total: 5 }), "Attempt 2 of 5");
  assert.equal(stepText({ step: "loading" }), "Loading the speaker model");
  assert.equal(stepText({ step: "nonsense" }), "");
  assert.equal(jobTitle({ kind: "enroll" }), "Enrolling your voice");
  assert.equal(jobTitle({ kind: "test" }), "Recognition test");
});

test("progress bar", () => {
  assert.equal(progress({ kind: "enroll", status: "running", step: "recording", n: 1, total: 5 }), 0);
  assert.equal(progress({ kind: "enroll", status: "running", step: "recording", n: 3, total: 5 }), 0.4);
  assert.equal(progress({ kind: "enroll", status: "running", step: "saving", n: 5, total: 5 }), 1);
  assert.equal(progress({ kind: "test", status: "running", step: "listening", n: 3, total: 4, samples: [{}, {}] }), 0.5);
  assert.equal(progress({ kind: "test", status: "done", total: 4, samples: [{}] }), 1);
  assert.equal(progress({ kind: "test", status: "running", total: 4 }), 0);
  assert.equal(progress(null), 0);
  assert.equal(progress({ kind: "enroll", status: "running", step: "recording", n: 99, total: 5 }), 1);
});

test("one test attempt", () => {
  assert.equal(attemptText({ accepted: true, score: 0.714, band: "accepted" }), "Recognised (score 0.71)");
  assert.equal(attemptText({ accepted: false, score: 0.31, band: "failed" }), "Not recognised (score 0.31)");
  assert.equal(attemptText({ accepted: false, score: null, band: "very_low", hint: "I could barely hear that." }), "I could barely hear that.");
  assert.equal(attemptText({ accepted: false, band: "not_enrolled" }), "Not recognised"); // Part 24
});

test("test summary", () => {
  assert.equal(testSummary({ attempts: 5, accepted: 5 }), "Your voice was recognised 5 out of 5 times.");
  assert.equal(testSummary({ attempts: 5, accepted: 0 }), "Your voice was not recognised in any of the 5 attempts.");
  assert.equal(testSummary({ attempts: 5, accepted: 3 }), "Your voice was recognised 3 out of 5 times.");
  assert.equal(testSummary({ attempts: 1, accepted: 1 }), "Your voice was recognised.");
  assert.equal(testSummary({ attempts: 1, accepted: 0 }), "Your voice was not recognised.");
  assert.equal(testSummary({ attempts: 0 }), "Nothing was scored.");
  assert.equal(testSummary(null), "Nothing was scored.");
});

test("outcome of a finished job", () => {
  assert.equal(outcome({ status: "running" }), "");
  assert.equal(outcome({ status: "idle" }), "");
  assert.equal(outcome({ status: "cancelled" }), "Stopped. Nothing was changed.");
  assert.equal(outcome({ status: "failed", message: "Nothing was heard." }), "Nothing was heard.");
  assert.equal(outcome({ status: "failed" }), "The job failed.");
  assert.equal(outcome({ status: "done", kind: "enroll", saved: true, message: "Voiceprint saved. Restart." }), "Voiceprint saved. Restart.");
  assert.equal(outcome({ status: "done", kind: "test", report: { attempts: 2, accepted: 2 }, message: "Test finished." }),
    "Your voice was recognised 2 out of 2 times. Test finished.");
});

test("enrol score line and voice state", () => {
  assert.equal(enrollScoreLine({ min_score: 0.8123, mean_score: 0.9 }), "How well your samples agree with each other: lowest 0.81, average 0.90.");
  assert.equal(enrollScoreLine(null), "");
  assert.equal(enrolledText(null), "");
  assert.equal(enrolledText({ configured: false }), "Settings can't be read");
  assert.equal(enrolledText({ configured: true, enrolled: false }), "Not enrolled");
  assert.equal(enrolledText({ configured: true, enrolled: false, error: "voiceprint could not be read" }), "voiceprint could not be read");
  assert.match(enrolledText({ configured: true, enrolled: true, samples: 5, enrolled_at: 1700000000 }), /^Enrolled, 5 samples on /);
  assert.equal(enrolledText({ configured: true, enrolled: true, samples: 5, enrolled_at: null }), "Enrolled, 5 samples");
});
