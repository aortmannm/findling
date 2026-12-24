import assert from "node:assert/strict";
import { test } from "node:test";
import type { SearchResult } from "./api.ts";
import { ServerError } from "./api.ts";
import { type Sources, searchAnywhere, withTimeout } from "./searchFlow.ts";

const result = (query: string): SearchResult => ({ query, took_ms: 1, hits: [] });
const never = (): Promise<SearchResult> => new Promise(() => {});

function sources(over: Partial<Sources> = {}): Sources {
  return {
    server: async () => result("server"),
    local: async () => result("local"),
    hasLocal: () => true,
    online: () => true,
    reachable: () => true,
    timeoutMs: 20,
    onTimeout: () => {},
    ...over,
  };
}

test("online, the server answers", async () => {
  assert.equal((await searchAnywhere("q", sources())).mode, "server");
});

test("offline, the server is not even asked", async () => {
  let asked = false;
  const s = sources({
    online: () => false,
    server: async () => {
      asked = true;
      return result("s");
    },
  });
  assert.equal((await searchAnywhere("q", s)).mode, "offline");
  assert.equal(asked, false);
});

test("when the server was recently unreachable, the copy is used immediately", async () => {
  let asked = false;
  const s = sources({
    reachable: () => false,
    server: async () => {
      asked = true;
      return result("s");
    },
  });
  assert.equal((await searchAnywhere("q", s)).mode, "offline");
  assert.equal(asked, false);
});

test("a server that hangs is given up after the timeout", async () => {
  const answer = await searchAnywhere("q", sources({ server: (_q, signal) => hangUntil(signal) }));
  assert.equal(answer.mode, "offline");
});

test("after one search timed out, the next one doesn't wait for the server", async () => {
  let reachable = true;
  let asked = 0;
  const s = sources({
    reachable: () => reachable,
    onTimeout: () => {
      reachable = false;
    },
    server: (_q, signal) => {
      asked++;
      return hangUntil(signal);
    },
  });
  await searchAnywhere("q", s);
  assert.equal((await searchAnywhere("q2", s)).mode, "offline");
  assert.equal(asked, 1);
});

test("the time shown for an offline answer includes the wait for the server", async () => {
  const s = sources({ server: (_q, signal) => hangUntil(signal), timeoutMs: 60 });
  assert.ok((await searchAnywhere("q", s)).result.took_ms >= 55);
});

test("network errors, proxy errors and 403 fall back to the copy", async () => {
  for (const failure of [
    new TypeError("Failed to fetch"),
    new ServerError(403),
    new ServerError(502),
    new ServerError(504),
  ]) {
    const s = sources({ server: async () => Promise.reject(failure) });
    assert.equal((await searchAnywhere("q", s)).mode, "offline");
  }
});

test("a server that answered with a non-proxy client error is not second-guessed", async () => {
  const s = sources({ server: async () => Promise.reject(new ServerError(400)) });
  await assert.rejects(searchAnywhere("q", s), ServerError);
});

test("without a copy, the failure is reported", async () => {
  const s = sources({
    hasLocal: () => false,
    server: async () => Promise.reject(new TypeError("x")),
  });
  await assert.rejects(searchAnywhere("q", s), TypeError);
});

test("a newer search cancels this one without falling back", async () => {
  const controller = new AbortController();
  const pending = searchAnywhere(
    "q",
    sources({ server: (_q, signal) => hangUntil(signal), timeoutMs: 5_000 }),
    controller.signal,
  );
  controller.abort();
  await assert.rejects(pending, { name: "AbortError" });
});

test("withTimeout gives up on a promise that never settles", async () => {
  assert.equal(await withTimeout(never(), 10), undefined);
  assert.equal(await withTimeout(Promise.resolve(7), 10), 7);
});

function hangUntil(signal: AbortSignal): Promise<SearchResult> {
  return new Promise((_, reject) => {
    signal.addEventListener("abort", () => reject(signal.reason), { once: true });
  });
}
