import assert from "node:assert/strict";
import { test } from "node:test";
import { staleCaches } from "./caches.ts";

test("an update drops old app shells but keeps the model and its runtime", () => {
  const keys = ["recallo-100", "recallo-200", "recallo-runtime", "transformers-cache", "other"];
  assert.deepEqual(staleCaches(keys, "recallo-200"), ["recallo-100"]);
});
