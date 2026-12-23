import { describe, expect, it, vi } from "vitest";

const fetched: string[] = [];
/** Two invented notes; the vectors don't matter here. */
const ITEMS = ["1", "2"].map((id) => ({
  source: "notes",
  id,
  kind: "note",
  title: `CV version ${id}`,
  text: "Baker",
  url: null,
  updated: `2026-01-0${id}T00:00:00Z`,
  date: null,
  tags: [],
  vector: "AAAA",
}));

vi.mock("./http.ts", () => ({
  apiFetch: async (url: string) => {
    fetched.push(url);
    await new Promise((resolve) => setTimeout(resolve, 20));
    const bundle = {
      format: 1,
      epoch: "e1",
      user: "u1",
      sources: ["notes"],
      seq: 1,
      model: "m",
      items: url.includes("epoch") ? [] : ITEMS,
      deleted: [],
      more: false,
    };
    return new Response(JSON.stringify(bundle), { status: 200 });
  },
}));

import { search, sync } from "./offline.ts";

describe("sync", () => {
  it("a sync asked for while one runs joins it instead of fetching the copy twice", async () => {
    const counts = await Promise.all([sync(), sync()]);
    expect(counts).toEqual([2, 2]);
    expect(fetched).toHaveLength(1);
  });
});

describe("search limited to a workspace", () => {
  const only = (...keys: string[]) => ({ bounds: null, undated: false, keys: new Set(keys) });

  it("finds only its items, and lists them without a query", async () => {
    await sync();
    const found = async (q: string, ...keys: string[]) =>
      (await search(q, undefined, 20, only(...keys))).map((h) => h.id);
    expect(await found("CV", "notes:2")).toEqual(["2"]);
    expect(await found("", "notes:2")).toEqual(["2"]);
    expect(await found("CV")).toEqual([]);
  });
});
