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

import { keepCurrent, type SyncProgress, search, sync } from "./offline.ts";
import { database } from "./offlineDb.ts";
import { build } from "./offlineIndex.ts";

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

describe("search", () => {
  let seq = 100;
  const item = (id: string, title: string, vector = "") => ({
    ...(page(0, [id], 0).items[0] as object),
    title,
    vector,
  });
  /** Sync one page; a new `epoch` replaces the copy. */
  const receive = async (epoch: string, items: object[], deleted: string[] = []) => {
    const gone = deleted.map((id) => ({ source: "notes", id }));
    answer = async () => Response.json({ ...page(++seq, [], 0), epoch, items, deleted: gone });
    await sync();
  };
  const titles = async (query: string) => (await search(query)).map((hit) => hit.title).sort();

  it("finds items, whether the index was built before or not", async () => {
    await receive("s1", [item("a", "Blue bicycle"), item("b", "Red bicycle")]);
    expect(await titles("bicycle")).toEqual(["Blue bicycle", "Red bicycle"]);
  });

  it("knows items added, changed and deleted since the index was built", async () => {
    await receive("s2", [item("a", "Blue bicycle"), item("b", "Red bicycle")]);
    await keepCurrent();
    await receive("s2", [item("a", "Blue scooter"), item("c", "Old bicycle")], ["b"]);
    expect(await titles("bicycle")).toEqual(["Old bicycle"]);
    expect(await titles("scooter")).toEqual(["Blue scooter"]);
  });

  it("a replaced copy leaves nothing of the old one", async () => {
    await receive("s3", [item("a", "Blue bicycle")]);
    await keepCurrent();
    await receive("s4", [item("z", "Green kayak")]);
    expect(await titles("bicycle")).toEqual([]);
    expect(await titles("kayak")).toEqual(["Green kayak"]);
  });

  it("changes synced while the index is being built are not lost", async () => {
    await receive("s5", [item("a", "Blue bicycle")]);
    const running = build();
    await receive("s5", [item("a", "Blue scooter"), item("b", "Red scooter")]);
    await running;
    expect(await titles("scooter")).toEqual(["Blue scooter", "Red scooter"]);
    expect(await titles("bicycle")).toEqual([]);
  });

  it("an index of a copy replaced meanwhile is thrown away", async () => {
    await receive("s6", [item("a", "Blue bicycle")]);
    const running = build();
    await receive("s7", [item("b", "Green kayak")]);
    await running;
    expect(await titles("bicycle")).toEqual([]);
    expect(await titles("kayak")).toEqual(["Green kayak"]);
  });

  it("indexes every item of a copy larger than one batch", async () => {
    const many = Array.from({ length: 1201 }, (_, i) => item(`n${i}`, `Entry number${i}x`));
    await receive("s8", many);
    await keepCurrent();
    expect(await (await database()).count("changed")).toBe(0);
    expect((await search("number1200x"))[0]?.title).toBe("Entry number1200x");
  });

  it("finds by meaning with a query vector", async () => {
    const vector = (...values: number[]) =>
      btoa(String.fromCharCode(...new Uint8Array(new Int8Array(values).buffer)));
    await receive("s9", [item("a", "Dog", vector(127, 0)), item("b", "Tax", vector(0, 127))]);
    const hits = await search("puppy", new Float32Array([1, 0]));
    expect(hits.map((hit) => hit.title)).toEqual(["Dog"]);
  });
});
