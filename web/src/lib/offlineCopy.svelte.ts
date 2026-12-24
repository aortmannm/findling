/**
 * The offline copy's state on this device, shared by the search page, the
 * "Kept offline" page and the sidebar: stored items, kept originals and the
 * in-browser model for searching by meaning without a connection.
 */

import type { Hit, SearchResult } from "./api.ts";
import { connection } from "./connection.svelte.ts";
import * as embedder from "./embed.ts";
import { loadModelNow, onConnectionChange, thisDevice } from "./modelPolicy.ts";
import { openFile } from "./nativeApp.ts";
import * as offline from "./offline.ts";
import { withTimeout } from "./searchFlow.ts";

const SYNC_EVERY_MS = 10 * 60 * 1000;
/** A sync that broke off is tried again after this long, doubling up to the maximum. */
const RETRY_MS = 5_000;
const RETRY_MAX_MS = 60_000;
/** Longer than a query embedding ever takes once the model is loaded. */
const EMBED_TIMEOUT_MS = 1_500;

export type ModelState = "off" | "loading" | "ready" | "failed";

class OfflineCopy {
  stored = $state(0);
  synced = $state<string | undefined>(undefined);
  /** A sync is running (on a new device, the first one fetches the whole copy). */
  syncing = $state(false);
  /** Changes the running sync still has to fetch; 0 when done or not known. */
  remaining = $state(0);
  /** The last sync broke off; it is tried again. */
  interrupted = $state(false);
  modelState = $state<ModelState>("off");
  /** Why the model failed to load, if it did. */
  modelError = $state<string | null>(null);
  /** How much of the model is downloaded, 0 to 1, while it loads. */
  modelProgress = $state(0);
  kept = $state<offline.Pin[]>([]);
  /** "<source>:<id>" of the item being downloaded, if any. */
  pinning = $state<string | null>(null);
  keptKeys = $derived(new Set(this.kept.map((p) => p.key)));
  /** Service workers and the browser's model cache exist only on HTTPS or localhost. */
  /** Whether the browser keeps this site's data under storage pressure; null: unknown. */
  persistent = $state<boolean | null>(null);
  readonly secure = typeof window !== "undefined" && window.isSecureContext;
  #started = false;
  #retry: ReturnType<typeof setTimeout> | undefined;
  #retryMs = RETRY_MS;
  #lastRefresh = 0;
  #counting: Promise<void> | undefined;

  /**
   * Count the stored items once. Cheap, and needed at once: a search offline right
   * after start uses the copy only if it knows there is one.
   */
  counted(): Promise<void> {
    this.#counting ??= offline.load().then(
      (n) => {
        this.stored = n;
      },
      () => undefined,
    );
    return this.#counting;
  }

  /**
   * Load what is stored and keep it current; later calls do nothing. Everything but
   * the item count waits until the page is idle, so it never competes with the first
   * paint or the first keystroke.
   */
  start(): void {
    if (this.#started) return;
    this.#started = true;
    void (async () => {
      await this.counted();
      // Without a confirmed server, the next search is local: load the index now.
      const prepare = (): void => void offline.prepare().catch(() => undefined);
      if (this.stored > 0 && !connection.reachable) prepare();
      window.addEventListener("offline", prepare);
      await offline.nextIdle(2_000);
      void this.keepStorage();
      this.kept = await offline.pins();
      this.synced = await offline.lastSynced();
      connection.onReconnect(() => void this.refresh());
      // Timers stand still while the app is in the background: catch up on return.
      document.addEventListener("visibilitychange", () => {
        if (document.visibilityState !== "visible") return;
        if (this.interrupted || Date.now() - this.#lastRefresh > SYNC_EVERY_MS) void this.refresh();
      });
      // On a new device the items come first: the model's 235 MB would starve them.
      if (this.stored === 0) await this.refresh();
      else void this.refresh();
      this.loadModelIfDue();
      onConnectionChange(() => this.loadModelIfDue());
    })();
    setInterval(() => void this.refresh(), SYNC_EVERY_MS);
  }

  /**
   * Ask the browser not to evict the copy, the model and kept originals when space
   * runs low. Chrome decides on its own (an installed app is usually granted), so
   * this is asked again whenever the user stores something on purpose.
   */
  async keepStorage(): Promise<void> {
    if (!this.secure || !navigator.storage?.persist) return;
    try {
      this.persistent =
        (await navigator.storage.persisted()) || (await navigator.storage.persist());
    } catch {
      this.persistent = false;
    }
  }

  async refresh(): Promise<void> {
    clearTimeout(this.#retry);
    this.#lastRefresh = Date.now();
    this.syncing = true;
    try {
      this.stored = await offline.sync(({ stored, remaining }) => {
        this.stored = stored;
        this.remaining = remaining;
        this.#retryMs = RETRY_MS;
      });
      this.synced = await offline.lastSynced();
      this.interrupted = false;
      // Not awaited: the copy is complete, only its index is still being built.
      void offline.keepCurrent().catch(() => undefined);
    } catch (error) {
      // Keep what is stored. A refusal (signed out, copy disabled) won't change by itself.
      this.interrupted = !(error instanceof offline.SyncRefused && error.status < 500);
      // With the server unreachable, the reconnect starts the next sync.
      if (this.interrupted && connection.reachable) {
        clearTimeout(this.#retry);
        this.#retry = setTimeout(() => void this.refresh(), this.#retryMs);
        this.#retryMs = Math.min(this.#retryMs * 2, RETRY_MAX_MS);
      }
    } finally {
      this.syncing = false;
      this.remaining = 0;
    }
  }

  /** Fetch the model where offline use is likely (see modelPolicy.ts). */
  loadModelIfDue(): void {
    if (this.modelState === "loading" || this.modelState === "ready") return;
    if (loadModelNow(thisDevice(this.secure, embedder.requested()))) void this.loadModel();
  }

  /** The user asked for the model on this device; it stays wanted on later visits. */
  requestModel(): void {
    embedder.request();
    void this.keepStorage();
    void this.loadModel();
  }

  async loadModel(): Promise<void> {
    this.modelState = "loading";
    this.modelError = null;
    this.modelProgress = 0;
    embedder.onProgress((share) => {
      this.modelProgress = share;
    });
    try {
      await embedder.model();
      this.modelState = "ready";
    } catch (error) {
      // Shown on the page: on a phone there is no console to read it from.
      this.modelError = error instanceof Error ? error.message : String(error);
      this.modelState = "failed";
    }
  }

  async keep(hit: Hit): Promise<boolean> {
    this.pinning = `${hit.source}:${hit.id}`;
    void this.keepStorage();
    try {
      await offline.pin(hit.source, hit.id, hit.title);
      this.kept = await offline.pins();
      return true;
    } catch {
      return false;
    } finally {
      this.pinning = null;
    }
  }

  async drop(key: string): Promise<void> {
    await offline.unpin(key);
    this.kept = await offline.pins();
  }

  open(pin: offline.Pin): void {
    void openFile(pin.blob, pin.filename);
  }

  pinFor(hit: Hit): offline.Pin | undefined {
    return this.kept.find((p) => p.key === `${hit.source}:${hit.id}`);
  }

  async search(text: string, filter?: offline.OfflineFilter): Promise<SearchResult> {
    const started = performance.now();
    // Meaning needs the model; if it stalls, the keyword search still answers.
    const vector =
      this.modelState === "ready" && text.trim()
        ? await withTimeout(
            embedder.embed(text).catch(() => undefined),
            EMBED_TIMEOUT_MS,
          )
        : undefined;
    const hits = await offline.search(text, vector, undefined, filter);
    return { query: text, took_ms: performance.now() - started, hits };
  }
}

export const offlineCopy = new OfflineCopy();
