import assert from "node:assert/strict";
import { test } from "node:test";
import { networkOrCached, staleCaches } from "./caches.ts";

test("an update drops old app shells but keeps the model and its runtime", () => {
  const keys = ["seekloft-100", "seekloft-200", "findling-runtime", "transformers-cache", "other"];
  assert.deepEqual(staleCaches(keys, "seekloft-200"), ["seekloft-100"]);
});

test("an update drops the caches from before the rename", () => {
  const keys = [
    "recallo-100",
    "recallo-runtime",
    "findling-100",
    "findling-runtime",
    "seekloft-200",
  ];
  assert.deepEqual(staleCaches(keys, "seekloft-200"), [
    "recallo-100",
    "recallo-runtime",
    "findling-100",
  ]);
});

const after = <T>(ms: number, value: T): Promise<T> =>
  new Promise((resolve) => setTimeout(() => resolve(value), ms));

test("a quick network answers", async () => {
  assert.equal(await networkOrCached(after(5, "fresh"), async () => "cached", 50), "fresh");
});

test("a slow network gives way to the cached copy", async () => {
  assert.equal(await networkOrCached(after(200, "fresh"), async () => "cached", 20), "cached");
});

test("without a cached copy a slow network is still awaited", async () => {
  assert.equal(await networkOrCached(after(60, "fresh"), async () => undefined, 20), "fresh");
});

test("offline, the cached copy answers; without one, the failure", async () => {
  const down = Promise.reject(new Error("offline"));
  down.catch(() => undefined);
  assert.equal(await networkOrCached(down, async () => "cached", 50), "cached");
  await assert.rejects(networkOrCached(Promise.reject(new Error("x")), async () => undefined, 50));
});
