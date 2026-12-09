/**
 * IndexedDB storage and sync logic for notes (offline-first).
 *
 * Sync model (local-first, last-writer-wins per note):
 * - Every local change writes to IDB immediately and queues a pending change.
 * - pushChanges sends each pending change to the server, then deletes it.
 *   On create, it sends the CURRENT IDB note (not the original payload),
 *   so items added between create and push are not lost.
 * - pullChanges skips any note that has pending local changes, so the server
 *   never overwrites unsynced local state.
 * - The server uses upsert on create (idempotent), so retried creates are safe.
 */

import { type DBSchema, type IDBPDatabase, openDB } from "idb";
import { apiFetch } from "./http.ts";

export interface CheckItem {
  text: string;
  checked: boolean;
}

export interface Note {
  id: string;
  title: string;
  items: CheckItem[];
  pinned: boolean;
  created_at: number;
  updated_at: number;
}

interface PendingChange {
  key: string;
  kind: "create" | "update" | "delete";
  note_id: string;
  timestamp: number;
}

interface NotesDB extends DBSchema {
  notes: { key: string; value: Note };
  pending: { key: string; value: PendingChange };
  meta: { key: string; value: { key: string; value: string } };
}

let _db: IDBPDatabase<NotesDB> | undefined;

async function db(): Promise<IDBPDatabase<NotesDB>> {
  if (_db) return _db;
  _db = await openDB<NotesDB>("findling-notes", 1, {
    upgrade(database) {
      database.createObjectStore("notes", { keyPath: "id" });
      database.createObjectStore("pending", { keyPath: "key" });
      database.createObjectStore("meta", { keyPath: "key" });
    },
  });
  return _db;
}

export async function listNotes(): Promise<Note[]> {
  const d = await db();
  return d.getAll("notes");
}

export async function getNote(id: string): Promise<Note | undefined> {
  const d = await db();
  return d.get("notes", id);
}

export async function createNote(note: Note): Promise<void> {
  const d = await db();
  const tx = d.transaction(["notes", "pending"], "readwrite");
  await tx.objectStore("notes").put(note);
  await tx.objectStore("pending").put({
    key: `create-${note.id}`,
    kind: "create",
    note_id: note.id,
    timestamp: Date.now(),
  } satisfies PendingChange);
  await tx.done;
}

export async function updateNote(
  id: string,
  patch: { title?: string; items?: CheckItem[]; pinned?: boolean },
): Promise<void> {
  const d = await db();
  const tx = d.transaction(["notes", "pending"], "readwrite");
  const existing = await tx.objectStore("notes").get(id);
  if (!existing) return;
  const updated: Note = {
    ...existing,
    ...patch,
    updated_at: Date.now() / 1000,
  };
  await tx.objectStore("notes").put(updated);
  await tx.objectStore("pending").put({
    key: `update-${id}`,
    kind: "update",
    note_id: id,
    timestamp: Date.now(),
  } satisfies PendingChange);
  await tx.done;
}

export async function deleteNote(id: string): Promise<void> {
  const d = await db();
  const tx = d.transaction(["notes", "pending"], "readwrite");
  await tx.objectStore("notes").delete(id);
  await tx.objectStore("pending").put({
    key: `delete-${id}`,
    kind: "delete",
    note_id: id,
    timestamp: Date.now(),
  } satisfies PendingChange);
  await tx.done;
}

export async function pushChanges(): Promise<void> {
  const d = await db();
  const pending = await d.getAll("pending");
  for (const change of pending) {
    try {
      if (change.kind === "create" || change.kind === "update") {
        const rtx = d.transaction(["notes", "pending"], "readwrite");
        const note = await rtx.objectStore("notes").get(change.note_id);
        const cur = await rtx.objectStore("pending").get(change.key);
        await rtx.done;
        if (!note || !cur) continue;
        const body = { id: note.id, title: note.title, items: note.items, pinned: note.pinned };
        if (change.kind === "create") {
          await apiFetch("/api/v1/notes", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          });
        } else {
          await apiFetch(`/api/v1/notes/${change.note_id}`, {
            method: "PUT",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          });
        }
        const dtx = d.transaction("pending", "readwrite");
        const still = await dtx.store.get(change.key);
        if (still && still.timestamp === cur.timestamp) {
          await dtx.store.delete(change.key);
        }
        await dtx.done;
      } else if (change.kind === "delete") {
        await apiFetch(`/api/v1/notes/${change.note_id}`, { method: "DELETE" });
        const dtx = d.transaction("pending", "readwrite");
        const still = await dtx.store.get(change.key);
        if (still && still.timestamp === change.timestamp) {
          await dtx.store.delete(change.key);
        }
        await dtx.done;
      }
    } catch {
      break;
    }
  }
}

export async function pullChanges(): Promise<Note[]> {
  const d = await db();
  const meta = await d.get("meta", "last_sync");
  const since = meta?.value ?? "0";
  const res = await apiFetch(`/api/v1/notes/sync?since=${since}`);
  if (!res.ok) return d.getAll("notes");
  const data: { notes: Note[]; deleted: string[] } = await res.json();
  const tx = d.transaction(["notes", "pending"], "readwrite");
  const pending = await tx.objectStore("pending").getAll();
  const dirty = new Set(pending.map((c) => c.note_id));
  for (const note of data.notes) {
    if (!dirty.has(note.id)) {
      await tx.objectStore("notes").put(note);
    }
  }
  for (const id of data.deleted) {
    if (!dirty.has(id)) {
      await tx.objectStore("notes").delete(id);
    }
  }
  const result = await tx.objectStore("notes").getAll();
  await tx.done;
  await d.put("meta", { key: "last_sync", value: String(Date.now() / 1000) });
  return result;
}

export async function syncNotes(): Promise<Note[]> {
  await pushChanges();
  return pullChanges();
}

/** Reset the cached IDB connection (for tests only). */
export function _resetDB(): void {
  if (_db) {
    _db.close();
    _db = undefined;
  }
}

/** Fuzzy match scoring: 1.0 prefix, 0.8 contains, 0.5 word match, 0.3 edit distance. */
export function fuzzyMatch(query: string, candidate: string): number {
  const q = query.toLowerCase().trim();
  const c = candidate.toLowerCase().trim();
  if (!q) return 0;
  if (c.startsWith(q)) return 1.0;
  if (c.includes(q)) return 0.8;
  const words = c.split(/\s+/);
  if (words.some((w) => w.startsWith(q))) return 0.5;
  const dist = editDistance(q, c);
  const maxLen = Math.max(q.length, c.length);
  if (maxLen === 0) return 0;
  const similarity = 1 - dist / maxLen;
  if (similarity > 0.5) return similarity * 0.3;
  return 0;
}

function editDistance(a: string, b: string): number {
  const m = a.length;
  const n = b.length;
  const prev = new Array<number>(n + 1);
  const curr = new Array<number>(n + 1);
  for (let j = 0; j <= n; j++) prev[j] = j;
  for (let i = 1; i <= m; i++) {
    curr[0] = i;
    for (let j = 1; j <= n; j++) {
      const cost = a[i - 1] === b[j - 1] ? 0 : 1;
      const del = (prev[j] ?? 0) + 1;
      const ins = (curr[j - 1] ?? 0) + 1;
      const sub = (prev[j - 1] ?? 0) + cost;
      curr[j] = Math.min(del, ins, sub);
    }
    for (let j = 0; j <= n; j++) prev[j] = curr[j] ?? 0;
  }
  return prev[n] ?? 0;
}
