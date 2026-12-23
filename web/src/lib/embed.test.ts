import assert from "node:assert/strict";
import { test } from "node:test";
import { downloadShare, model } from "./embed.ts";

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

test("download progress counts the bytes of every model file together", () => {
  assert.equal(downloadShare(new Map()), 0);
  // The small files come first; alone they would show 100 % and then drop back.
  assert.equal(downloadShare(new Map([["config.json", { loaded: 1_000, total: 1_000 }]])), 0);
  const files = new Map([
    ["config.json", { loaded: 1_000, total: 1_000 }],
    ["onnx/model.onnx", { loaded: 50_000, total: 199_000 }],
  ]);
  assert.equal(downloadShare(files), 0.255);
  // A file whose size isn't known yet doesn't count as done.
  files.set("tokenizer.json", { loaded: 0, total: 0 });
  assert.equal(downloadShare(files), 0.255);
});
