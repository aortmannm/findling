import { describe, expect, it, vi } from "vitest";

const fetched: string[] = [];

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
      items: [],
      deleted: [],
      more: false,
    };
    return new Response(JSON.stringify(bundle), { status: 200 });
  },
}));

import { sync } from "./offline.ts";

describe("sync", () => {
  it("a sync asked for while one runs joins it instead of fetching the copy twice", async () => {
    const counts = await Promise.all([sync(), sync()]);
    expect(counts).toEqual([0, 0]);
    expect(fetched).toHaveLength(1);
  });
});
