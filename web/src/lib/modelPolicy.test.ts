import assert from "node:assert/strict";
import { test } from "node:test";
import { type Device, loadModelNow } from "./modelPolicy.ts";

const device = (over: Partial<Device> = {}): Device => ({
  secure: true,
  installed: true,
  metered: false,
  requested: false,
  ...over,
});

test("the installed app loads the model on its own", () => {
  assert.equal(loadModelNow(device()), true);
});

test("the installed app waits while the connection is metered", () => {
  assert.equal(loadModelNow(device({ metered: true })), false);
});

test("a plain browser tab loads the model only when asked", () => {
  assert.equal(loadModelNow(device({ installed: false })), false);
  assert.equal(loadModelNow(device({ installed: false, requested: true })), true);
});

test("a request from the user overrides a metered connection", () => {
  assert.equal(loadModelNow(device({ installed: false, metered: true, requested: true })), true);
});

test("without HTTPS there is no model at all", () => {
  assert.equal(loadModelNow(device({ secure: false, requested: true })), false);
});
