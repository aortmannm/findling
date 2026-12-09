import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

let mockFetch: ((url: string, init?: RequestInit) => Promise<Response>) | undefined;

vi.mock("./http.ts", () => ({
  apiFetch: async (url: string, init?: RequestInit) => {
    if (mockFetch) return mockFetch(url, init);
    return new Response("{}", { status: 200 });
  },
}));

import {
  _resetDB,
  createNote,
  deleteNote,
  listNotes,
  type Note,
  pullChanges,
  pushChanges,
  updateNote,
} from "./notes.ts";

function makeNote(id: string, items: Array<{ text: string; checked: boolean }> = []): Note {
  return {
    id,
    title: `Note ${id}`,
    items,
    pinned: false,
    created_at: Date.now() / 1000,
    updated_at: Date.now() / 1000,
  };
}

beforeEach(() => {
  _resetDB();
  indexedDB.deleteDatabase("findling-notes");
  mockFetch = undefined;
});
afterEach(() => {
  _resetDB();
});

describe("IDB CRUD", () => {
  it("creates and lists notes", async () => {
    await createNote(makeNote("a1"));
    const all = await listNotes();
    expect(all).toHaveLength(1);
    expect(all[0]?.id).toBe("a1");
  });

  it("add 5 items rapidly then reload from IDB — all present", async () => {
    await createNote(makeNote("rapid"));
    for (let i = 1; i <= 5; i++) {
      const items = Array.from({ length: i }, (_, j) => ({
        text: `Item ${j + 1}`,
        checked: false,
      }));
      await updateNote("rapid", { items });
    }
    _resetDB();
    const all = await listNotes();
    expect(all).toHaveLength(1);
    const loaded = all[0];
    expect(loaded?.items).toHaveLength(5);
    expect(loaded?.items.map((i) => i.text)).toEqual([
      "Item 1",
      "Item 2",
      "Item 3",
      "Item 4",
      "Item 5",
    ]);
  });

  it("update coalesces pending changes per note", async () => {
    await createNote(makeNote("coalesce"));
    await updateNote("coalesce", { items: [{ text: "A", checked: false }] });
    await updateNote("coalesce", {
      items: [
        { text: "A", checked: false },
        { text: "B", checked: false },
      ],
    });
    const { openDB } = await import("idb");
    const d = await openDB("findling-notes", 1);
    const pending = await d.getAll("pending");
    d.close();
    const updateKeys = pending.filter((p) => p.kind === "update");
    expect(updateKeys).toHaveLength(1);
  });

  it("delete removes note from IDB", async () => {
    await createNote(makeNote("del"));
    await deleteNote("del");
    expect(await listNotes()).toHaveLength(0);
  });
});

describe("pushChanges", () => {
  it("sends current IDB items, not stale create payload", async () => {
    const fetches: Array<{ url: string; body: string }> = [];
    mockFetch = async (url: string, init?: RequestInit) => {
      fetches.push({ url, body: (init?.body as string) ?? "" });
      return new Response("{}", { status: 200 });
    };

    await createNote(makeNote("push1"));
    await updateNote("push1", {
      items: [
        { text: "Milk", checked: false },
        { text: "Bread", checked: false },
      ],
    });
    await pushChanges();

    const createCall = fetches.find((f) => f.url === "/api/v1/notes");
    expect(createCall).toBeDefined();
    const body = JSON.parse(createCall?.body ?? "{}");
    expect(body.items).toHaveLength(2);
    expect(body.items[0].text).toBe("Milk");
  });

  it("clears pending queue after successful push", async () => {
    mockFetch = async () => new Response("{}", { status: 200 });

    await createNote(makeNote("clear"));
    await pushChanges();

    const { openDB } = await import("idb");
    const d = await openDB("findling-notes", 1);
    const pending = await d.getAll("pending");
    d.close();
    expect(pending).toHaveLength(0);
  });
});

describe("pullChanges", () => {
  it("does not overwrite note with pending local changes", async () => {
    const serverNote: Note = {
      id: "pull1",
      title: "Server version",
      items: [],
      pinned: false,
      created_at: 1000,
      updated_at: 1000,
    };
    mockFetch = async () =>
      new Response(JSON.stringify({ notes: [serverNote], deleted: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    const localNote = makeNote("pull1");
    localNote.items = [{ text: "Local item", checked: false }];
    await createNote(localNote);

    const result = await pullChanges();
    const note = result.find((n) => n.id === "pull1");
    expect(note).toBeDefined();
    expect(note?.items).toHaveLength(1);
    expect(note?.items[0]?.text).toBe("Local item");
  });

  it("applies server changes for notes without pending changes", async () => {
    const serverNote: Note = {
      id: "pull2",
      title: "From server",
      items: [{ text: "Server item", checked: true }],
      pinned: false,
      created_at: 1000,
      updated_at: 2000,
    };
    mockFetch = async () =>
      new Response(JSON.stringify({ notes: [serverNote], deleted: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    const result = await pullChanges();
    expect(result).toHaveLength(1);
    expect(result[0]?.title).toBe("From server");
    expect(result[0]?.items[0]?.checked).toBe(true);
  });

  it("does not delete note with pending local changes", async () => {
    mockFetch = async () =>
      new Response(JSON.stringify({ notes: [], deleted: ["keep-me"] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });

    await createNote(makeNote("keep-me"));
    const result = await pullChanges();
    expect(result.find((n) => n.id === "keep-me")).toBeDefined();
  });
});
