import assert from "node:assert/strict";
import { test } from "node:test";
import { staleCaches } from "./caches.ts";

test("an update drops old app shells but keeps the model and its runtime", () => {
  const keys = ["findling-100", "findling-200", "findling-runtime", "transformers-cache", "other"];
  assert.deepEqual(staleCaches(keys, "findling-200"), ["findling-100"]);
});

test("an update drops the caches from before the rename", () => {
  const keys = ["recallo-100", "recallo-runtime", "findling-200", "findling-runtime"];
  assert.deepEqual(staleCaches(keys, "findling-200"), ["recallo-100", "recallo-runtime"]);
});
