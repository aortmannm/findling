import { beforeEach, describe, expect, it, vi } from "vitest";

const fetched: string[] = [];
type Answer = (url: string, init?: RequestInit) => Promise<Response>;
let answer: Answer;

vi.mock("./http.ts", () => ({
  apiFetch: (url: string, init?: RequestInit) => {
    fetched.push(url);
    return answer(url, init);
  },
}));

import { type SyncProgress, sync } from "./offline.ts";

const page = (seq: number, ids: string[], remaining: number) => ({
  format: 1,
  epoch: "e1",
  user: "u1",
  sources: ["notes"],
  seq,
  model: "m",
  items: ids.map((id) => ({
    source: "notes",
    id,
    kind: "note",
    title: id,
    text: "",
    url: null,
    updated: "2026-01-01T00:00:00Z",
    tags: [],
    vector: "",
  })),
  deleted: [],
  more: remaining > 0,
  remaining,
});

describe("sync", () => {
  beforeEach(() => {
    fetched.length = 0;
  });

  it("a sync asked for while one runs joins it instead of fetching the copy twice", async () => {
    answer = async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
      return Response.json(page(1, [], 0));
    };
    const counts = await Promise.all([sync(), sync()]);
    expect(counts).toEqual([0, 0]);
    expect(fetched).toHaveLength(1);
  });

  it("gives up on an answer that stops half-way, and the next sync starts afresh", async () => {
    answer = async (_url, init) =>
      new Response(
        new ReadableStream({
          start(controller) {
            controller.enqueue(new TextEncoder().encode('{"format":'));
            init?.signal?.addEventListener("abort", () => controller.error(init.signal?.reason));
          },
        }),
      );
    await expect(sync(undefined, 30)).rejects.toThrow();
    answer = async () => Response.json(page(1, [], 0));
    expect(await sync()).toBe(0);
  });

  it("reports the stored and the outstanding items after every page", async () => {
    const pages = [page(3, ["a", "b"], 1), page(4, ["c"], 0)];
    answer = async () => Response.json(pages.shift());
    const seen: SyncProgress[] = [];
    expect(await sync((p) => seen.push(p))).toBe(3);
    expect(seen).toEqual([
      { stored: 2, remaining: 1 },
      { stored: 3, remaining: 0 },
    ]);
  });
});
