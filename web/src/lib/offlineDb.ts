/** The offline copy's database, shared by the page and the worker that builds its index. */

import { type DBSchema, type IDBPDatabase, openDB } from "idb";
import type { TextIndex } from "./textIndex.ts";

export interface OfflineItem {
  key: string; // "<source>:<id>"
  source: string;
  id: string;
  kind: string;
  title: string;
  text: string;
  url: string | null;
  updated: string;
  /** When the thing happened; missing in copies made before the server sent it. */
  date?: string | null;
  tags: string[];
  /** Missing in copies made before the server sent it. */
  extra?: Record<string, unknown>;
  vector: Int8Array;
}

export interface Pin {
  key: string; // "<source>:<id>"
  title: string;
  filename: string;
  blob: Blob;
  pinned: string;
}

/** What a search needs of every item; the rest is read for the hits only. */
export interface SearchPart {
  keys: string[];
  dates: (string | null)[];
  /** The items' vectors, one after the other, `dimensions` bytes each. */
  vectors: Int8Array;
  dimensions: number;
  text: TextIndex;
}

export interface StoredIndex extends SearchPart {
  /** Differs for every build. */
  build: string;
}

interface Schema extends DBSchema {
  items: { key: string; value: OfflineItem };
  meta: { key: string; value: string | number };
  pins: { key: string; value: Pin };
  /** The search index over `items`, under the key "current". */
  index: { key: string; value: StoredIndex };
  /** Items changed or deleted since the index was built, each with a unique stamp. */
  changed: { key: string; value: string };
}

export type Database = IDBPDatabase<Schema>;

let db: Promise<Database> | undefined;

export function database(): Promise<Database> {
  db ??= openDB<Schema>("seekloft", 3, {
    upgrade(d, oldVersion) {
      if (oldVersion < 1) {
        d.createObjectStore("items", { keyPath: "key" });
        d.createObjectStore("meta");
      }
      if (oldVersion < 2) d.createObjectStore("pins", { keyPath: "key" });
      if (oldVersion < 3) {
        d.createObjectStore("index");
        d.createObjectStore("changed");
      }
    },
    // Another tab runs a newer version: let it upgrade.
    blocking(_current, _blocked, event) {
      (event.target as IDBDatabase).close();
      db = undefined;
    },
  });
  return db;
}

/** Differs on every call (`crypto.randomUUID` exists only on HTTPS). */
export function stamp(): string {
  return `${Date.now()}-${Math.random()}`;
}
