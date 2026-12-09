/**
 * Reactive Svelte 5 store for notes. Offline-first with periodic sync.
 */

import { connection } from "./connection.svelte.ts";
import type { CheckItem, Note } from "./notes.ts";
import * as db from "./notes.ts";

const SYNC_INTERVAL = 30_000;

class NotesStore {
  notes = $state<Note[]>([]);
  loading = $state(false);
  syncing = $state(false);
  #timer: ReturnType<typeof setInterval> | undefined;
  #unsubReconnect: (() => void) | undefined;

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
    this.#unsubReconnect?.();
  }

  async load(): Promise<void> {
    this.notes = await db.listNotes();
  }

  async sync(): Promise<void> {
    if (this.syncing || !connection.reachable) return;
    this.syncing = true;
    try {
      this.notes = await db.syncNotes();
    } catch {
      // offline or error — keep local state
    } finally {
      this.syncing = false;
    }
  }

  async create(title: string, items: CheckItem[]): Promise<Note> {
    const note: Note = {
      id: crypto.randomUUID().replace(/-/g, "").slice(0, 16),
      title,
      items,
      pinned: false,
      created_at: Date.now() / 1000,
      updated_at: Date.now() / 1000,
    };
    await db.createNote(note);
    this.notes = [note, ...this.notes];
    if (connection.reachable) void this.sync();
    return note;
  }

  async update(
    id: string,
    patch: { title?: string; items?: CheckItem[]; pinned?: boolean },
  ): Promise<void> {
    const idx = this.notes.findIndex((n) => n.id === id);
    const existing = this.notes[idx];
    if (idx >= 0 && existing) {
      this.notes[idx] = { ...existing, ...patch, updated_at: Date.now() / 1000 };
    }
    await db.updateNote(id, patch);
    if (connection.reachable) void this.sync();
  }

  async delete(id: string): Promise<void> {
    await db.deleteNote(id);
    this.notes = this.notes.filter((n) => n.id !== id);
    if (connection.reachable) void this.sync();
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
