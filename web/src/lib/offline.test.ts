import assert from "node:assert/strict";
import { test } from "node:test";
import { nextStep } from "./offline.ts";

const bundle = { epoch: "e1", user: "7" };

test("a delta for the stored user's copy is applied", () => {
  assert.equal(nextStep("e1", "7", bundle), "apply");
});

test("a new epoch replaces the copy", () => {
  assert.equal(nextStep("e0", "7", bundle), "replace");
  assert.equal(nextStep(undefined, "7", bundle), "replace");
});

test("a full answer for another user replaces the copy", () => {
  assert.equal(nextStep(undefined, "3", bundle), "replace");
  assert.equal(nextStep("e0", undefined, bundle), "replace");
});

test("a delta for a copy that belongs to someone else is fetched again from the start", () => {
  // A copy stored before the user was recorded, or by another account, under the
  // current epoch: dropping it and applying only the delta would leave it empty.
  assert.equal(nextStep("e1", undefined, bundle), "refetch");
  assert.equal(nextStep("e1", "3", bundle), "refetch");
});
