import assert from "node:assert/strict";
import { test } from "node:test";
import { wheelTarget } from "./ui/scrollFade.ts";

const row = { scrollLeft: 100, max: 400 };
const wheel = (deltaX: number, deltaY: number, deltaMode = 0) => ({ deltaX, deltaY, deltaMode });

test("a vertical wheel turn scrolls the row sideways", () => {
  assert.equal(wheelTarget(wheel(0, 60), row), 160);
  assert.equal(wheelTarget(wheel(0, -60), row), 40);
});

test("line-based wheels move by whole lines", () => {
  assert.equal(wheelTarget(wheel(0, 3, 1), row), 148);
});

test("horizontal gestures are left to the browser", () => {
  assert.equal(wheelTarget(wheel(40, 10), row), null);
});

test("the page scrolls on once the row reaches its end", () => {
  assert.equal(wheelTarget(wheel(0, 60), { scrollLeft: 400, max: 400 }), null);
  assert.equal(wheelTarget(wheel(0, -60), { scrollLeft: 0, max: 400 }), null);
});

test("a row that fits never takes the wheel", () => {
  assert.equal(wheelTarget(wheel(0, 60), { scrollLeft: 0, max: 0 }), null);
});
