/**
 * The offline copy's state on this device, shared by the search page, the
 * "Kept offline" page and the sidebar: stored items, kept originals and the
 * optional in-browser model for searching by meaning.
 */

import type { Hit, SearchResult } from "./api.ts";
import * as embedder from "./embed.ts";
import * as offline from "./offline.ts";

const SYNC_EVERY_MS = 10 * 60 * 1000;

export type ModelState = "off" | "loading" | "ready" | "failed";

class OfflineCopy {
  stored = $state(0);
  synced = $state<string | undefined>(undefined);
  semantic = $state(false);
  modelState = $state<ModelState>("off");
  kept = $state<offline.Pin[]>([]);
  /** "<source>:<id>" of the item being downloaded, if any. */
  pinning = $state<string | null>(null);
  keptKeys = $derived(new Set(this.kept.map((p) => p.key)));
  /** Service workers and the browser's model cache exist only on HTTPS or localhost. */
  readonly secure = typeof window !== "undefined" && window.isSecureContext;
  #started = false;

  /** Load what is stored and keep it current; later calls do nothing. */
  start(): void {
    if (this.#started) return;
    this.#started = true;
    // Without this, Android may evict the copy, the model and kept originals when
    // space runs low. Chrome decides on its own (installed apps are usually granted).
    if (this.secure) void navigator.storage?.persist?.().catch(() => false);
    void (async () => {
      this.stored = await offline.load();
      this.kept = await offline.pins();
      this.synced = await offline.lastSynced();
      this.semantic = embedder.wanted();
      if (this.semantic && this.secure) void this.loadModel();
      await this.refresh();
    })();
    setInterval(() => void this.refresh(), SYNC_EVERY_MS);
  }

  async refresh(): Promise<void> {
    try {
      this.stored = await offline.sync();
      this.synced = await offline.lastSynced();
    } catch {
      // offline or the copy is disabled: keep what is stored
    }
  }

  async loadModel(): Promise<void> {
    this.modelState = "loading";
    try {
      await embedder.model();
      this.modelState = "ready";
    } catch {
      this.modelState = "failed";
    }
  }

  setSemantic(on: boolean): void {
    this.semantic = on;
    embedder.setWanted(on);
    if (on) void this.loadModel();
  }

  /** One line about the model, empty when it is off. */
  get modelText(): string {
    switch (this.modelState) {
      case "loading":
        return "Downloading the model…";
      case "ready":
        return "Ready.";
      case "failed":
        return "The model could not be loaded.";
      default:
        return "";
    }
  }

  async keep(hit: Hit): Promise<boolean> {
    this.pinning = `${hit.source}:${hit.id}`;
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
    window.open(URL.createObjectURL(pin.blob), "_blank", "noopener");
  }

  pinFor(hit: Hit): offline.Pin | undefined {
    return this.kept.find((p) => p.key === `${hit.source}:${hit.id}`);
  }

  async search(text: string): Promise<SearchResult> {
    const started = performance.now();
    const vector = this.modelState === "ready" ? await embedder.embed(text) : undefined;
    const hits = offline.search(text, vector);
    return { query: text, took_ms: performance.now() - started, hits };
  }
}

export const offlineCopy = new OfflineCopy();
