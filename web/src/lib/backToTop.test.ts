import assert from "node:assert/strict";
import { test } from "node:test";
import { scrollBehavior, showBackToTop } from "./backToTop.ts";

test("back to top shows only after more than one screen of scrolling", () => {
  assert.equal(showBackToTop(0, 800), false);
  assert.equal(showBackToTop(800, 800), false, "exactly one screen is not yet enough");
  assert.equal(showBackToTop(801, 800), true);
  assert.equal(showBackToTop(500, 0), false, "no layout yet");
});

test("back to top respects reduced motion", () => {
  assert.equal(scrollBehavior(true), "auto");
  assert.equal(scrollBehavior(false), "smooth");
});
