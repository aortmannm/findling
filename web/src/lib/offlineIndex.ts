/**
 * The stored search index over the offline copy. Building it takes seconds on a phone, so
 * it happens in a worker after a sync, and the result is kept in IndexedDB. Items changed
 * since then are indexed on the fly when the index is opened.
 */

import { database, type OfflineItem, type SearchPart, stamp } from "./offlineDb.ts";
import { IndexBuilder, open, type Searchable } from "./textIndex.ts";

const BATCH = 500;
/** With more changes than this, building anew beats indexing them on every start. */
const REBUILD_AFTER = 1_000;

/** An item's date: its own, else when it changed (copies from before `date` lack it). */
function itemDate(item: OfflineItem): string | null {
  return item.date === undefined ? item.updated : item.date;
}

class PartBuilder {
  readonly #keys: string[] = [];
  readonly #dates: (string | null)[] = [];
  readonly #vectors: Int8Array[] = [];
  readonly #text = new IndexBuilder();

  add(item: OfflineItem): void {
    this.#keys.push(item.key);
    this.#dates.push(itemDate(item));
    this.#vectors.push(item.vector);
    this.#text.add(item.title, item.text, item.tags);
  }

  finish(): SearchPart {
    const dimensions = this.#vectors.reduce((most, v) => Math.max(most, v.length), 0);
    const vectors = new Int8Array(this.#keys.length * dimensions);
    this.#vectors.forEach((vector, i) => {
      vectors.set(vector, i * dimensions);
    });
    return {
      keys: this.#keys,
      dates: this.#dates,
      vectors,
      dimensions,
      text: this.#text.finish(),
    };
  }
}

/**
 * Build the index over all items and store it. A sync may write meanwhile: whatever it
 * changes gets a new stamp, so it stays marked as changed since this build.
 */
export async function build(): Promise<void> {
  const d = await database();
  const before = d.transaction(["changed", "meta"]);
  const copy = await before.objectStore("meta").get("copyId");
  const keys = await before.objectStore("changed").getAllKeys();
  const stamps = await before.objectStore("changed").getAll();

  const part = new PartBuilder();
  let range: IDBKeyRange | undefined;
  for (;;) {
    const items = await d.getAll("items", range, BATCH);
    for (const item of items) part.add(item);
    const last = items.at(-1);
    if (!last || items.length < BATCH) break;
    range = IDBKeyRange.lowerBound(last.key, true);
  }

  const tx = d.transaction(["index", "changed", "meta"], "readwrite");
  // The copy was replaced meanwhile: this index is about items that are gone.
  if ((await tx.objectStore("meta").get("copyId")) === copy) {
    const id = stamp();
    void tx.objectStore("index").put({ ...part.finish(), build: id }, "current");
    void tx.objectStore("meta").put(id, "build");
    const changed = tx.objectStore("changed");
    const now = new Map<string, string>();
    const [nowKeys, nowStamps] = await Promise.all([changed.getAllKeys(), changed.getAll()]);
    nowKeys.forEach((key, i) => {
      now.set(key, nowStamps[i] ?? "");
    });
    keys.forEach((key, i) => {
      if (now.get(key) === stamps[i]) void changed.delete(key);
    });
  }
  await tx.done;
}

/** `build` in a worker, so the page stays responsive; on the page if there is none. */
async function buildAside(): Promise<void> {
  if (typeof Worker === "undefined") return build();
  try {
    await new Promise<void>((resolve, reject) => {
      const worker = new Worker(new URL("./offlineIndex.worker.ts", import.meta.url), {
        type: "module",
      });
      const end = (settle: () => void): void => {
        worker.terminate();
        settle();
      };
      worker.onmessage = ({ data }: MessageEvent<string | null>) =>
        end(() => (data === null ? resolve() : reject(new Error(data))));
      worker.onerror = () => end(() => reject(new Error("the index worker failed")));
    });
  } catch {
    await build();
  }
}

let building: Promise<void> | undefined;

function buildOnce(): Promise<void> {
  building ??= buildAside().finally(() => {
    building = undefined;
  });
  return building;
}

/** After a sync: have an index ready before the connection is gone. */
export async function keepCurrent(): Promise<void> {
  const d = await database();
  if ((await d.count("items")) === 0) return;
  const built = await d.get("meta", "build");
  if (!built || (await d.count("changed")) > REBUILD_AFTER) await buildOnce();
}

/** One searchable part of the copy; `gone` marks items a later change replaced. */
export interface OpenPart extends SearchPart {
  search: Searchable;
  gone: Uint8Array;
}

interface Opened {
  build: string | number;
  revision: number;
  parts: OpenPart[];
}

let opened: Opened | undefined;
let opening: Promise<OpenPart[]> | undefined;
/** Counts the changes a sync on this page made to the copy. */
let revision = 0;

/** The copy changed: the next search opens the index again. */
export function changed(): void {
  revision++;
}

/** The index in memory: the stored one and the changes since. Built first if missing. */
export function openIndex(): Promise<OpenPart[]> {
  opening ??= openNow().finally(() => {
    opening = undefined;
  });
  return opening;
}

async function openNow(): Promise<OpenPart[]> {
  if (opened?.revision === revision) return opened.parts;
  const d = await database();
  if (!(await d.get("meta", "build"))) await buildOnce();
  const at = revision;
  const tx = d.transaction(["index", "changed", "items", "meta"]);
  const id = (await tx.objectStore("meta").get("build")) ?? "";
  let main = opened?.build === id ? opened.parts[0] : undefined;
  if (!main) {
    const stored = await tx.objectStore("index").get("current");
    if (stored) main = openPart(stored);
  }
  const keys = await tx.objectStore("changed").getAllKeys();
  const items = await Promise.all(keys.map((key) => tx.objectStore("items").get(key)));
  await tx.done;
  // Replaced by a sync a moment ago: nothing is indexed until its next page is in.
  if (!main) return [];
  const replaced = new Set(keys);
  main.keys.forEach((key, i) => {
    main.gone[i] = replaced.has(key) ? 1 : 0;
  });
  const recent = new PartBuilder();
  for (const item of items) if (item) recent.add(item);
  opened = { build: id, revision: at, parts: [main, openPart(recent.finish())] };
  return opened.parts;
}

function openPart(part: SearchPart): OpenPart {
  return { ...part, search: open(part.text), gone: new Uint8Array(part.keys.length) };
}
