/**
 * The offline copy: every item's text and a small vector in IndexedDB, kept current
 * with delta bundles, and searched in the browser when the server can't be reached.
 */

import type { Hit } from "./api.ts";
import { displayType } from "./displayType.ts";
import { apiFetch } from "./http.ts";
import { type Database, database, type OfflineItem, type Pin, stamp } from "./offlineDb.ts";
import { changed, type OpenPart, openIndex } from "./offlineIndex.ts";
import { score } from "./textIndex.ts";
import { type Bounds, inRange } from "./timeRange.ts";

export type { OfflineItem, Pin } from "./offlineDb.ts";
export { keepCurrent } from "./offlineIndex.ts";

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

const SNIPPET = 160;

/** How many items are stored. Cheap: nothing is read into memory. */
export async function load(): Promise<number> {
  return (await database()).count("items");
}

/** Load the search index into memory, so the first offline search doesn't wait for it. */
export async function prepare(): Promise<void> {
  await openIndex();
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
      const all = d.transaction(["items", "index", "changed", "meta"], "readwrite");
      void all.objectStore("items").clear();
      void all.objectStore("index").clear();
      void all.objectStore("changed").clear();
      void all.objectStore("meta").delete("build");
      void all.objectStore("meta").put(stamp(), "copyId");
      await all.done;
      changed();
      epoch = bundle.epoch;
      await dropPinsOutside(d, bundle.sources);
    }
    const allowed = new Set(bundle.sources);
    const now = stamp();
    const tx = d.transaction(["items", "changed", "meta"], "readwrite");
    for (const gone of bundle.deleted) {
      const key = `${gone.source}:${gone.id}`;
      await tx.objectStore("items").delete(key);
      await tx.objectStore("changed").put(now, key);
    }
    for (const raw of bundle.items) {
      if (!allowed.has(raw.source)) continue;
      const item: OfflineItem = {
        ...raw,
        key: `${raw.source}:${raw.id}`,
        vector: decode(raw.vector),
      };
      await tx.objectStore("items").put(item);
      await tx.objectStore("changed").put(now, item.key);
    }
    seq = bundle.seq;
    await tx.objectStore("meta").put(bundle.epoch, "epoch");
    await tx.objectStore("meta").put(seq, "seq");
    await tx.objectStore("meta").put(COPY_VERSION, "copy");
    await tx.objectStore("meta").put(new Date().toISOString(), "synced");
    await tx.done;
    if (bundle.items.length > 0 || bundle.deleted.length > 0) changed();
    const stored = await d.count("items");
    onPage?.({ stored, remaining: bundle.remaining ?? 0 });
    if (!bundle.more) return stored;
    await nextIdle(); // a long catch-up must not hold the page
  }
}

/** Kept originals of sources the user may no longer see are deleted with the copy. */
async function dropPinsOutside(d: Database, sources: string[]): Promise<void> {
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

/** Narrows an offline search, with the same rules as the server's filters. */
export interface OfflineFilter {
  bounds: Bounds | null;
  /** With a range: also include items that have no date. */
  undated: boolean;
}

/** An item by where it is in the index. */
interface Place {
  part: OpenPart;
  at: number;
  score: number;
}

/**
 * Search the offline copy. Keyword scores (normalised to the best hit) and, when a query
 * vector is given, cosine similarity to each item's vector are blended, with meaning
 * weighted higher, like the server's hybrid search. Items outside the time range are
 * left out before scoring. An empty query with a range lists the items in it, newest first.
 */
export async function search(
  query: string,
  queryVector?: Float32Array,
  limit = 20,
  filter: OfflineFilter = { bounds: null, undated: false },
): Promise<Hit[]> {
  const ranged =
    filter.bounds !== null && (filter.bounds.from !== null || filter.bounds.to !== null);
  const asked = query.trim() !== "";
  if (!asked && !ranged) return [];
  const parts = await openIndex();
  const places: Place[] = parts.flatMap((part) =>
    part.keys.flatMap((_, at) =>
      part.gone[at] || !inRange(part.dates[at], filter.bounds, filter.undated)
        ? []
        : [{ part, at, score: 0 }],
    ),
  );
  if (!asked) {
    const time = ({ part, at }: Place): number => Date.parse(part.dates[at] ?? "") || 0;
    const newest = places.sort((a, b) => time(b) - time(a)).slice(0, limit);
    // Not ranked: like the server, every hit of a date listing scores 1.
    return read(
      newest.map((place) => ({ ...place, score: 1 })),
      [],
    );
  }
  // Every word must match (prefix, small typos). Without a query vector, fall back to
  // any word; with one, meaning covers that case better than partial matches.
  let best = scoreWords(parts, places, query, "all");
  if (best === 0 && !queryVector) best = scoreWords(parts, places, query, "any");
  const keywordWeight = queryVector ? 0.35 : 1;
  for (const place of places) {
    if (best > 0) place.score *= keywordWeight / best;
    if (queryVector) {
      const similarity = similarityTo(place, queryVector);
      if (similarity > 0.25) place.score += similarity * 0.65;
    }
  }
  const top = places
    .filter((place) => place.score > 0)
    .sort((a, b) => b.score - a.score)
    .slice(0, limit);
  return read(top, query.split(/\s+/).filter(Boolean));
}

/** Set every place's keyword score; returns the best one. */
function scoreWords(
  parts: OpenPart[],
  places: Place[],
  query: string,
  match: "all" | "any",
): number {
  const scores = score(
    parts.map((part) => part.search),
    query,
    match,
  );
  const byPart = new Map(parts.map((part, p) => [part, scores[p]]));
  let best = 0;
  for (const place of places) {
    place.score = byPart.get(place.part)?.[place.at] ?? 0;
    if (place.score > best) best = place.score;
  }
  return best;
}

function similarityTo({ part, at }: Place, vector: Float32Array): number {
  const { vectors, dimensions } = part;
  const start = at * dimensions;
  let dot = 0;
  for (let i = 0; i < dimensions; i++) dot += (vectors[start + i] ?? 0) * (vector[i] ?? 0);
  return dot / 127;
}

/** The hits at `places`; an item deleted a moment ago is left out. */
async function read(places: Place[], terms: string[]): Promise<Hit[]> {
  const store = (await database()).transaction("items").store;
  const items = await Promise.all(places.map(({ part, at }) => store.get(part.keys[at] ?? "")));
  return items.flatMap((item, i) => {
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
        score: places[i]?.score ?? 0,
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
