import assert from "node:assert/strict";
import { test } from "node:test";
import { apiProblem, problem } from "./http.ts";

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

test("anything else becomes http_<status>", async () => {
  assert.deepEqual(await apiProblem(new Response("Bad Gateway", { status: 502 })), {
    status: 502,
    code: "http_502",
    message: "Error 502",
  });
  assert.equal(await problem(json(500, { detail: "old shape" })), "Error 500");
});
