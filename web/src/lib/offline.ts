/**
 * The offline copy: every item's text and a small vector in IndexedDB, kept current
 * with delta bundles, and searched in the browser when the server can't be reached.
 */

import { type DBSchema, type IDBPDatabase, openDB } from "idb";
import MiniSearch from "minisearch";
import type { Hit } from "./api.ts";
import { displayType } from "./displayType.ts";
import { apiFetch } from "./http.ts";
import { type Bounds, inRange } from "./timeRange.ts";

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

interface BundleItem extends Omit<OfflineItem, "key" | "vector"> {
  vector: string; // base64 int8
}

interface Bundle {
  format: number; // the item shape's version; a new one comes with a new epoch
  epoch: string; // changes with the server's copy and with the sources the user may see
  user: string; // whose copy this is
  sources: string[]; // the sources the user may see
  seq: number;
  model: string;
  items: BundleItem[];
  deleted: { source: string; id: string }[];
  more: boolean;
  /** Changes still to fetch after this page; missing from older servers. */
  remaining?: number;
}

export interface Pin {
  key: string; // "<source>:<id>"
  title: string;
  filename: string;
  blob: Blob;
  pinned: string;
}

interface Schema extends DBSchema {
  items: { key: string; value: OfflineItem };
  meta: { key: string; value: string | number };
  pins: { key: string; value: Pin };
}

const SNIPPET = 160;

let db: Promise<IDBPDatabase<Schema>> | undefined;
let index: MiniSearch<OfflineItem> | undefined;
let byKey = new Map<string, OfflineItem>();

function database(): Promise<IDBPDatabase<Schema>> {
  db ??= openDB<Schema>("seekloft", 2, {
    upgrade(d, oldVersion) {
      if (oldVersion < 1) {
        d.createObjectStore("items", { keyPath: "key" });
        d.createObjectStore("meta");
      }
      if (oldVersion < 2) d.createObjectStore("pins", { keyPath: "key" });
    },
  });
  return db;
}

function newIndex(): MiniSearch<OfflineItem> {
  return new MiniSearch<OfflineItem>({
    idField: "key",
    fields: ["title", "text", "tags"],
    storeFields: [],
    searchOptions: { boost: { title: 3 }, prefix: true },
  });
}

/** How many items are stored. Cheap: the copy is read into memory only when searched. */
export async function load(): Promise<number> {
  return (await database()).count("items");
}

let building: Promise<void> | undefined;
/** Set when a sync writes items while no index exists, so a build in flight redoes its read. */
let stale = false;

/**
 * The in-memory index over the stored copy, built on first use. With thousands of
 * items this takes seconds on a phone, so it is built in small chunks that leave the
 * page responsive, and never at start-up while the server answers.
 */
export function prepare(): Promise<void> {
  building ??= (async () => {
    let all: OfflineItem[];
    let fresh: MiniSearch<OfflineItem>;
    do {
      stale = false;
      all = await (await database()).getAll("items");
      fresh = newIndex();
      await fresh.addAllAsync(all, { chunkSize: 200 });
    } while (stale);
    byKey = new Map(all.map((i) => [i.key, i]));
    index = fresh;
  })();
  building.catch(() => {
    building = undefined;
  });
  return building;
}

function decode(base64: string): Int8Array {
  const bytes = Uint8Array.from(atob(base64), (c) => c.charCodeAt(0));
  return new Int8Array(bytes.buffer);
}

/**
 * Bumped when a stored copy may be wrong in a way deltas can't repair, so every device
 * fetches its copy anew once. 2: copies emptied by a user check that dropped the items
 * but then applied only a delta (see `nextStep`).
 */
const COPY_VERSION = 2;

/** What a sync answer means for the stored copy. */
export type Step = "apply" | "replace" | "refetch";

/**
 * How to use `bundle`, the answer to a request that carried `sentEpoch`, for a copy
 * stored for `storedUser`. The server sends everything (from seq 0) only when the epoch
 * it got is not current; otherwise it sends a delta. A copy that has to be dropped
 * because it belongs to someone else must then be fetched again from the start: a
 * delta alone would leave it empty for good.
 */
export function nextStep(
  sentEpoch: string | undefined,
  storedUser: string | undefined,
  bundle: Pick<Bundle, "epoch" | "user">,
): Step {
  const full = sentEpoch !== bundle.epoch;
  if (storedUser !== bundle.user) return full ? "replace" : "refetch";
  return full ? "replace" : "apply";
}

let syncing: Promise<number> | undefined;

/** Where a sync stands after a page: items stored, and changes still to fetch. */
export interface SyncProgress {
  stored: number;
  remaining: number;
}

/** The server answered a sync with an error status. */
export class SyncRefused extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`offline sync failed: ${status}`);
    this.status = status;
  }
}

/** A page that brings no data for this long is given up. */
const STALL_MS = 20_000;

/**
 * Fetch one page. After a network change or a pause in the background, a phone's
 * request can hang for good, and every later sync would join it; so it is aborted when
 * no data arrives for `stallMs`. A slow page that keeps arriving is left alone.
 */
async function fetchPage(params: URLSearchParams, stallMs: number): Promise<Bundle> {
  const controller = new AbortController();
  const stalled = (): void => controller.abort(new Error("offline sync stalled"));
  let timer = setTimeout(stalled, stallMs);
  try {
    const response = await apiFetch(`/api/v1/offline/bundle?${params}`, {
      signal: controller.signal,
    });
    if (!response.ok) throw new SyncRefused(response.status);
    if (!response.body) return (await response.json()) as Bundle;
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let text = "";
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      clearTimeout(timer);
      timer = setTimeout(stalled, stallMs);
      text += decoder.decode(value, { stream: true });
    }
    return JSON.parse(text + decoder.decode()) as Bundle;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * Fetch what changed since the last sync. Returns the number of items now stored.
 * A call while a sync runs joins it: the start, a reconnect and the timer may all ask
 * at once, and two runs would fetch every page twice. `onPage` hears of every stored page.
 */
export function sync(
  onPage?: (progress: SyncProgress) => void,
  stallMs = STALL_MS,
): Promise<number> {
  syncing ??= runSync(onPage, stallMs).finally(() => {
    syncing = undefined;
  });
  return syncing;
}

async function runSync(
  onPage: ((progress: SyncProgress) => void) | undefined,
  stallMs: number,
): Promise<number> {
  const d = await database();
  const current = (await d.get("meta", "copy")) === COPY_VERSION;
  let epoch = current ? ((await d.get("meta", "epoch")) as string | undefined) : undefined;
  let seq = current ? (((await d.get("meta", "seq")) as number | undefined) ?? 0) : 0;
  for (;;) {
    const params = new URLSearchParams({ since: String(seq) });
    if (epoch) params.set("epoch", epoch);
    const bundle = await fetchPage(params, stallMs);
    const step = nextStep(epoch, (await d.get("meta", "user")) as string | undefined, bundle);
    if (step === "refetch") {
      // Another account's copy: ask for this one's from the start before dropping it.
      epoch = undefined;
      seq = 0;
      continue;
    }
    if ((await d.get("meta", "user")) !== bundle.user) {
      // Another account signed in on this device: nothing of the last one may stay.
      await d.clear("pins");
      await d.put("meta", bundle.user, "user");
    }
    if (step === "replace") {
      await d.clear("items");
      byKey.clear();
      if (index) index = newIndex();
      epoch = bundle.epoch;
      await dropPinsOutside(d, bundle.sources);
    }
    const allowed = new Set(bundle.sources);
    if (!index) stale = true;
    const tx = d.transaction(["items", "meta"], "readwrite");
    for (const gone of bundle.deleted) {
      const key = `${gone.source}:${gone.id}`;
      if (index && byKey.has(key)) index.discard(key);
      byKey.delete(key);
      await tx.objectStore("items").delete(key);
    }
    for (const raw of bundle.items) {
      if (!allowed.has(raw.source)) continue;
      const item: OfflineItem = {
        ...raw,
        key: `${raw.source}:${raw.id}`,
        vector: decode(raw.vector),
      };
      if (index) {
        if (byKey.has(item.key)) index.discard(item.key);
        byKey.set(item.key, item);
        index.add(item);
      }
      await tx.objectStore("items").put(item);
    }
    seq = bundle.seq;
    await tx.objectStore("meta").put(bundle.epoch, "epoch");
    await tx.objectStore("meta").put(seq, "seq");
    await tx.objectStore("meta").put(COPY_VERSION, "copy");
    await tx.objectStore("meta").put(new Date().toISOString(), "synced");
    await tx.done;
    const stored = await d.count("items");
    onPage?.({ stored, remaining: bundle.remaining ?? 0 });
    if (!bundle.more) return stored;
    await nextIdle(); // a long catch-up must not hold the page
  }
}

/** Kept originals of sources the user may no longer see are deleted with the copy. */
async function dropPinsOutside(d: IDBPDatabase<Schema>, sources: string[]): Promise<void> {
  const keep = new Set(sources);
  for (const key of await d.getAllKeys("pins")) {
    if (!keep.has(pinSource(key))) await d.delete("pins", key);
  }
}

/** The source of a pin key "<source>:<id>" (source names never contain ":"). */
export function pinSource(key: string): string {
  return key.slice(0, key.indexOf(":"));
}

/** Resolves when the browser is idle (or after a short wait where it can't tell). */
export function nextIdle(timeout = 1_000): Promise<void> {
  return new Promise((resolve) => {
    if (typeof requestIdleCallback === "function") {
      requestIdleCallback(() => resolve(), { timeout });
    } else {
      setTimeout(resolve, 50);
    }
  });
}

export async function lastSynced(): Promise<string | undefined> {
  return (await (await database()).get("meta", "synced")) as string | undefined;
}

function snippet(text: string, terms: string[]): string {
  const lower = text.toLowerCase();
  const at = Math.max(
    0,
    ...terms.map((t) => lower.indexOf(t.toLowerCase())).filter((i) => i >= 0),
    0,
  );
  const start = Math.max(0, at - 40);
  return (
    (start > 0 ? "…" : "") +
    text.slice(start, start + SNIPPET) +
    (text.length > start + SNIPPET ? "…" : "")
  );
}

/** An item's date: its own, else when it changed (copies from before `date` lack it). */
function itemDate(item: OfflineItem): string | null {
  return item.date === undefined ? item.updated : item.date;
}

/** Narrows an offline search, with the same rules as the server's filters. */
export interface OfflineFilter {
  bounds: Bounds | null;
  /** With a range: also include items that have no date. */
  undated: boolean;
}

/**
 * Search the offline copy. Keyword scores (MiniSearch, normalised to the best hit)
 * and, when a query vector is given, cosine similarity to each item's vector are
 * blended, with meaning weighted higher, like the server's hybrid search. Items
 * outside the time range are left out before scoring. An empty query with a range
 * lists the items in it, newest first.
 */
export async function search(
  query: string,
  queryVector?: Float32Array,
  limit = 20,
  filter: OfflineFilter = { bounds: null, undated: false },
): Promise<Hit[]> {
  const ranged =
    filter.bounds !== null && (filter.bounds.from !== null || filter.bounds.to !== null);
  if (!query.trim() && !ranged) return [];
  await prepare();
  if (!index) return [];
  const passes = (item: OfflineItem): boolean =>
    inRange(itemDate(item), filter.bounds, filter.undated);
  const scores = new Map<string, number>();
  if (!query.trim()) {
    const newest = [...byKey.values()]
      .filter(passes)
      .sort((a, b) => (Date.parse(itemDate(b) ?? "") || 0) - (Date.parse(itemDate(a) ?? "") || 0));
    // Not ranked: like the server, every hit of a date listing scores 1.
    for (const item of newest.slice(0, limit)) scores.set(item.key, 1);
  }
  // Every word must match (prefix, small typos). Without a query vector, fall back to
  // any word; with one, meaning covers that case better than partial matches.
  const allowed = (r: { id: unknown }): boolean => {
    const item = byKey.get(r.id as string);
    return item !== undefined && passes(item);
  };
  let keyword = query.trim()
    ? index.search(query, { combineWith: "AND", fuzzy: 0.15, filter: allowed })
    : [];
  if (query.trim() && keyword.length === 0 && !queryVector) {
    keyword = index.search(query, { combineWith: "OR", fuzzy: 0.15, filter: allowed });
  }
  const top = keyword[0]?.score ?? 1;
  const keywordWeight = queryVector ? 0.35 : 1;
  for (const r of keyword) scores.set(r.id as string, (r.score / top) * keywordWeight);
  if (queryVector && query.trim()) {
    for (const item of byKey.values()) {
      if (!passes(item)) continue;
      let dot = 0;
      for (let i = 0; i < item.vector.length; i++)
        dot += (item.vector[i] ?? 0) * (queryVector[i] ?? 0);
      const similarity = dot / 127;
      if (similarity > 0.25) scores.set(item.key, (scores.get(item.key) ?? 0) + similarity * 0.65);
    }
  }
  const terms = query.split(/\s+/).filter(Boolean);
  return [...scores.entries()]
    .sort((a, b) => b[1] - a[1]) // stable: the newest-first list keeps its order
    .slice(0, limit)
    .flatMap(([key, score]) => {
      const item = byKey.get(key);
      if (!item) return [];
      const shown = displayType(item.kind, item.title, item.extra);
      return [
        {
          source: item.source,
          id: item.id,
          kind: item.kind,
          type_label: shown.label,
          file_type: shown.fileType,
          doc_type: shown.docType,
          title: item.title,
          snippet: snippet(item.text, terms),
          url: item.url,
          updated: item.updated,
          date: item.date ?? null,
          score,
        },
      ];
    });
}

/** Download an item's original file from its service (through Seekloft) and keep it. */
export async function pin(source: string, id: string, title: string): Promise<Pin> {
  const response = await apiFetch(
    `/api/v1/items/${encodeURIComponent(source)}/${encodeURIComponent(id)}/original`,
  );
  if (!response.ok) throw new Error(`could not download: ${response.status}`);
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/.exec(disposition)?.[1];
  const entry: Pin = {
    key: `${source}:${id}`,
    title,
    filename: encoded ? decodeURIComponent(encoded) : title,
    blob: await response.blob(),
    pinned: new Date().toISOString(),
  };
  await (await database()).put("pins", entry);
  return entry;
}

export async function unpin(key: string): Promise<void> {
  await (await database()).delete("pins", key);
}

export async function pins(): Promise<Pin[]> {
  return (await database()).getAll("pins");
}
