/**
 * Reactive Svelte 5 store for notes. Offline-first with periodic sync.
 */

import { connection } from "./connection.svelte.ts";
import type { CheckItem, Note } from "./notes.ts";
import * as db from "./notes.ts";

const SYNC_INTERVAL = 30_000;

export type SyncStatus = "synced" | "pending" | "offline";

class NotesStore {
  notes = $state<Note[]>([]);
  loading = $state(false);
  syncing = $state(false);
  hasPending = $state(false);
  #timer: ReturnType<typeof setInterval> | undefined;
  #unsubReconnect: (() => void) | undefined;
  #gen = 0;
  #debouncedSync: ReturnType<typeof setTimeout> | undefined;
  #flushWrites: Promise<void> = Promise.resolve();

  get syncStatus(): SyncStatus {
    if (!connection.reachable) return "offline";
    if (this.hasPending || this.syncing) return "pending";
    return "synced";
  }

  async start(): Promise<void> {
    this.loading = true;
    try {
      this.notes = await db.listNotes();
    } finally {
      this.loading = false;
    }
    this.#timer = setInterval(() => void this.sync(), SYNC_INTERVAL);
    this.#unsubReconnect = connection.onReconnect(() => void this.sync());
    if (connection.reachable) void this.sync();
  }

  stop(): void {
    clearInterval(this.#timer);
    clearTimeout(this.#debouncedSync);
    this.#unsubReconnect?.();
  }

  #scheduleSync(): void {
    clearTimeout(this.#debouncedSync);
    this.#debouncedSync = setTimeout(() => {
      if (connection.reachable) void this.sync();
    }, 200);
  }

  async load(): Promise<void> {
    this.notes = await db.listNotes();
  }

  async sync(): Promise<void> {
    if (this.syncing || !connection.reachable) return;
    this.syncing = true;
    const gen = this.#gen;
    try {
      await this.#flushWrites;
      const pulled = await db.syncNotes();
      if (this.#gen === gen) {
        this.notes = pulled;
        this.hasPending = false;
      }
    } catch {
      // offline or error — keep local state
    } finally {
      this.syncing = false;
      if (this.#gen !== gen) void this.sync();
    }
  }

  async create(title: string, items: CheckItem[]): Promise<Note> {
    this.#gen++;
    const note: Note = {
      id: crypto.randomUUID().replace(/-/g, "").slice(0, 16),
      title,
      items,
      pinned: false,
      created_at: Date.now() / 1000,
      updated_at: Date.now() / 1000,
    };
    this.notes = [note, ...this.notes];
    this.hasPending = true;
    this.#scheduleSync();
    const w = db.createNote(note);
    this.#flushWrites = this.#flushWrites.then(
      () => w,
      () => w,
    );
    await w;
    return note;
  }

  async update(
    id: string,
    patch: { title?: string; items?: CheckItem[]; pinned?: boolean },
  ): Promise<void> {
    this.#gen++;
    const idx = this.notes.findIndex((n) => n.id === id);
    const existing = this.notes[idx];
    if (idx >= 0 && existing) {
      this.notes[idx] = { ...existing, ...patch };
    }
    this.hasPending = true;
    this.#scheduleSync();
    const w = db.updateNote(id, $state.snapshot(patch));
    this.#flushWrites = this.#flushWrites.then(
      () => w,
      () => w,
    );
  }

  async delete(id: string): Promise<void> {
    this.#gen++;
    this.notes = this.notes.filter((n) => n.id !== id);
    this.hasPending = true;
    this.#scheduleSync();
    const w = db.deleteNote(id);
    this.#flushWrites = this.#flushWrites.then(
      () => w,
      () => w,
    );
    await w;
  }

  allCheckItems(): CheckItem[] {
    const seen = new Set<string>();
    const result: CheckItem[] = [];
    for (const note of this.notes) {
      for (const item of note.items) {
        const lower = item.text.toLowerCase().trim();
        if (lower && !seen.has(lower)) {
          seen.add(lower);
          result.push(item);
        }
      }
    }
    return result;
  }
}

export const notesStore = new NotesStore();
