import assert from "node:assert/strict";
import { describe, test } from "node:test";
import { fuzzyMatch } from "./notes.ts";

describe("fuzzyMatch", () => {
  test("exact prefix scores 1.0", () => {
    assert.equal(fuzzyMatch("ban", "Bananas"), 1.0);
  });

  test("case insensitive", () => {
    assert.equal(fuzzyMatch("BAN", "bananas"), 1.0);
  });

  test("contains scores 0.8", () => {
    assert.equal(fuzzyMatch("nan", "Bananas"), 0.8);
  });

  test("edit distance match for close typo", () => {
    const score = fuzzyMatch("milch", "Milk");
    assert.ok(score > 0, `expected positive score for close typo, got ${score}`);
  });

  test("typo 'Banan' matches 'Bananas' via edit distance", () => {
    const score = fuzzyMatch("banan", "Bananas");
    assert.ok(score > 0, `expected positive score, got ${score}`);
  });

  test("typo 'bannana' matches 'Bananas'", () => {
    const score = fuzzyMatch("bannana", "Bananas");
    assert.ok(score > 0, `expected positive score, got ${score}`);
  });

  test("completely different string scores 0", () => {
    assert.equal(fuzzyMatch("xyz", "Bananas"), 0);
  });

  test("empty query scores 0", () => {
    assert.equal(fuzzyMatch("", "Bananas"), 0);
  });

  test("umlaut match", () => {
    const score = fuzzyMatch("käse", "Käsekuchen");
    assert.equal(score, 1.0);
  });

  test("partial umlaut", () => {
    const score = fuzzyMatch("kühl", "Kühlschrank");
    assert.equal(score, 1.0);
  });
});
