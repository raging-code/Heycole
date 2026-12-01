import test from "node:test";
import assert from "node:assert/strict";
import {
  codeComplete, failText, groupCode, normalizeCode, passwordLine, passwordProblem, recoveryLine, recoverFailText,
} from "../src/credLogic.js";

test("new password problems, in the order a person would fix them", () => {
  assert.equal(passwordProblem("", ""), "Type a new password.");
  assert.match(passwordProblem("short", "short"), /at least 8/);
  assert.match(passwordProblem("x".repeat(201), "x".repeat(201)), /at most 200/);
  assert.match(passwordProblem("          ", "          "), /only spaces/);
  assert.match(passwordProblem("same pass 1", "same pass 1", "same pass 1"), /same as the old/);
  assert.match(passwordProblem("good pass 1", "good pass 2"), /not the same/);
  assert.equal(passwordProblem("good pass 1", "good pass 1", "old pass 0"), "");
  assert.equal(passwordProblem("good pass 1", "good pass 1"), "");
});

test("recovery code typing", () => {
  assert.equal(normalizeCode("abcd-efgh ijkl"), "ABCDEFGHIJKL");
  assert.equal(normalizeCode(null), "");
  assert.equal(groupCode("abcdefghjklmnpqrstuv"), "ABCD-EFGH-JKLM-NPQR-STUV");
  assert.equal(groupCode("abcde"), "ABCD-E");
  assert.equal(groupCode("abcd"), "ABCD");
  assert.equal(groupCode("ABCD-EFGH-JKLM-NPQR-STUV-EXTRA"), "ABCD-EFGH-JKLM-NPQR-STUV");
  assert.equal(codeComplete("ABCD-EFGH-JKLM-NPQR-STUV"), true);
  assert.equal(codeComplete("ABCD-EFGH"), false);
});

test("status lines", () => {
  const now = Date.now();
  assert.match(passwordLine({ password: { source: "startup", updated_at: null } }), /start-up password/);
  assert.match(passwordLine({ password: { source: "saved", updated_at: now / 1000 - 600 } }, now), /changed 10 min ago/);
  assert.equal(passwordLine({ password: { source: "saved", updated_at: null } }), "Saved here");
  assert.equal(passwordLine(null), "");
  assert.match(recoveryLine({ recovery_code: { set: false, created_at: null } }), /No recovery code/);
  assert.match(recoveryLine({ recovery_code: { set: true, created_at: now / 1000 - 7200 } }, now), /Made 2 h ago. It works once/);
  assert.equal(recoveryLine({}), "");
});

test("failure wording", () => {
  assert.equal(failText({ status: 403, message: "x" }), "That password is wrong.");
  assert.match(failText({ status: 429 }), /Wait a minute/);
  assert.equal(failText({ status: 400, message: "the new password is the same as the old one" }), "the new password is the same as the old one");
  assert.equal(failText(null), "That did not work.");
  assert.equal(recoverFailText({ status: 401 }), "That recovery code is wrong.");
  assert.match(recoverFailText({ status: 429 }), /Wait a minute/);
  assert.equal(recoverFailText({ status: 400, message: "the password must be at least 8 characters" }), "the password must be at least 8 characters");
});
