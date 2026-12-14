import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { matchPercent, scoresApply } from "./score.ts";

describe("matchPercent", () => {
  test("a score from 0 to 1 reads as a whole percentage", () => {
    assert.equal(matchPercent(0.923), 92);
    assert.equal(matchPercent(1), 100);
    assert.equal(matchPercent(0), 0);
    assert.equal(matchPercent(0.005), 1);
  });

  test("an older server's missing score shows nothing", () => {
    assert.equal(matchPercent(null), null);
    assert.equal(matchPercent(undefined), null);
    assert.equal(matchPercent(Number.NaN), null);
    assert.equal(matchPercent("0.9"), null);
  });

  test("out-of-range scores (offline blend) stay within 0-100", () => {
    assert.equal(matchPercent(1.04), 100);
    assert.equal(matchPercent(-0.2), 0);
  });

  test("a list in score order reads in percentage order", () => {
    const shown = [0.97, 0.9, 0.9, 0.41, 0.4].map((s) => matchPercent(s) ?? -1);
    for (let i = 1; i < shown.length; i++) assert.ok((shown[i] ?? 0) <= (shown[i - 1] ?? 0));
  });
});

describe("scoresApply", () => {
  test("only a typed query is ranked", () => {
    assert.equal(scoresApply("ikea"), true);
    assert.equal(scoresApply("  "), false);
    assert.equal(scoresApply(""), false);
    assert.equal(scoresApply(undefined), false);
  });
});
