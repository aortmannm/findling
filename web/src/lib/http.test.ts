import assert from "node:assert/strict";
import { test } from "node:test";
import { apiFetch, apiProblem, onApiFetch, problem } from "./http.ts";

const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

test("reads the server's code and message", async () => {
  const response = json(401, {
    error: { code: "totp_required", message: "Enter the two-factor code." },
  });
  assert.deepEqual(await apiProblem(response), {
    status: 401,
    code: "totp_required",
    message: "Enter the two-factor code.",
  });
});

test("a request the app aborted (newer keystroke, timeout) doesn't mean the server is gone", async () => {
  let unreachable = 0;
  onApiFetch(
    () => {},
    () => unreachable++,
  );
  const real = globalThis.fetch;
  globalThis.fetch = (_input, init) =>
    Promise.reject(
      init?.signal?.aborted ? new DOMException("aborted", "AbortError") : new TypeError("down"),
    );
  try {
    const aborted = new AbortController();
    aborted.abort();
    await assert.rejects(apiFetch("/api/v1/search", { signal: aborted.signal }));
    assert.equal(unreachable, 0);
    await assert.rejects(apiFetch("/api/v1/search"));
    assert.equal(unreachable, 1);
  } finally {
    globalThis.fetch = real;
  }
});

test("anything else becomes http_<status>", async () => {
  assert.deepEqual(await apiProblem(new Response("Bad Gateway", { status: 502 })), {
    status: 502,
    code: "http_502",
    message: "Error 502",
  });
  assert.equal(await problem(json(500, { detail: "old shape" })), "Error 500");
});
