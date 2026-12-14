import assert from "node:assert/strict";
import { test } from "node:test";
import { model } from "./embed.ts";

test("after a failed model load, trying again loads it again", async () => {
  let calls = 0;
  const extractor = async () => ({ data: new Float32Array(1) });
  const load = async () => {
    calls += 1;
    if (calls === 1) throw new Error("network error");
    return extractor;
  };
  await assert.rejects(model(load), /network error/);
  assert.equal(await model(load), extractor);
  assert.equal(calls, 2);
});
