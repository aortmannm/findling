/**
 * What every signed-in page shares: who is signed in and which sources exist.
 * Loaded once by the app shell; pages read it instead of fetching it again.
 */

import { connection } from "./connection.svelte.ts";
import { humanize } from "./displayType.ts";
import { apiFetch, type Me, me } from "./http.ts";
import type { SyncProgress } from "./progress.ts";

export interface StatusSource {
  name: string;
  type: string;
  /** The name to show: "Paperless", "Home Assistant", "Paperless work". */
  label: string;
  saved: boolean;
  enabled: boolean;
  error: string | null;
  has_originals: boolean;
  /** Set while a sync runs. */
  progress: SyncProgress | null;
  last_sync: string | null;
  last_error: string | null;
  /** User name of the owner; null if that account was deleted. */
  owner: string | null;
  visibility: Visibility;
  /** Who it is shared with (visibility "users"); only for those who manage it. */
  shared_with: string[];
  /** The caller may change it: its owner, or an admin. */
  can_manage: boolean;
  /** Owner or visibility come from findling.toml. */
  pinned: boolean;
}

/** Who finds a source's items: its owner, the owner and chosen users, or everyone. */
export type Visibility = "private" | "users" | "everyone";

export interface Status {
  ask: boolean;
  sources: StatusSource[];
  load_errors: { origin: string; message: string }[];
}

/** Poll this often while a sync runs, and this often when idle on a page that watches. */
const BUSY_MS = 2_000;
const IDLE_MS = 15_000;

const SOURCES = "findling.sources";
const PINNABLE = "findling.pinnable";
const LABELS = "findling.sourceLabels";
const ROLE = "findling.role";

function remembered<T = string[]>(key: string, empty: string = "[]"): T {
  try {
    return JSON.parse(localStorage.getItem(key) ?? empty) as T;
  } catch {
    return JSON.parse(empty) as T;
  }
}

function remember(key: string, value: unknown): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // no storage: known for this page only
  }
}

class AppState {
  account = $state<Me | null>(null);
  /** Source names, remembered so the filter row also works offline. */
  sources = $state<string[]>(remembered(SOURCES));
  /** Sources whose originals can be kept on the device. */
  pinnable = $state<string[]>(remembered(PINNABLE));
  /** Display names per source name, remembered for offline use. */
  labels = $state<Record<string, string>>(remembered(LABELS, "{}"));
  canAsk = $state(false);
  /** The last full /api/v1/status answer, or null before the first one. */
  status = $state<Status | null>(null);
  /** Sources with a sync running right now. */
  syncing = $derived(this.status?.sources.filter((s) => s.progress !== null) ?? []);
  /**
   * The role from the last visit, so the navigation shows the right tabs at once
   * instead of adding "Sources" a moment later. Only the display uses it; the
   * server checks every admin call itself.
   */
  #role = $state<Me["role"] | null>(remembered<Me["role"] | null>(ROLE, "null"));
  isAdmin = $derived((this.account?.role ?? this.#role) === "admin");
  #started = false;
  #watchers = 0;
  #timer: ReturnType<typeof setTimeout> | undefined;

  /** Load once per page load; later calls do nothing. */
  start(): void {
    if (this.#started) return;
    this.#started = true;
    connection.start();
    void me()
      .then((m) => {
        this.account = m;
        if (m) {
          this.#role = m.role;
          remember(ROLE, m.role);
        }
        if (m?.must_enroll && location.pathname !== "/account/") location.assign("/account/");
      })
      .catch(() => undefined);
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible") void this.refreshStatus();
      else clearTimeout(this.#timer);
    });
    connection.onReconnect(() => {
      void me()
        .then((m) => {
          this.account = m;
          if (m) {
            this.#role = m.role;
            remember(ROLE, m.role);
          }
        })
        .catch(() => undefined);
      void this.refreshStatus();
    });
    void this.refreshStatus();
  }

  /**
   * Keep the status fresh while the caller is shown (the Sources page): polls
   * slowly when idle, so a sync that starts on its own shows up. Returns the stop.
   */
  watch(): () => void {
    this.#watchers += 1;
    void this.refreshStatus();
    return () => {
      this.#watchers -= 1;
      this.#schedule();
    };
  }

  async refreshStatus(): Promise<void> {
    clearTimeout(this.#timer);
    try {
      const response = await apiFetch("/api/v1/status");
      if (response.ok) this.useStatus((await response.json()) as Status);
    } catch {
      // offline: keep what we knew
    }
    this.#schedule();
  }

  /** Take a status answer (from /status or an endpoint that returns one). */
  useStatus(status: Status): void {
    this.status = status;
    this.canAsk = status.ask;
    this.sources = status.sources.map((s) => s.name);
    this.pinnable = status.sources.filter((s) => s.has_originals).map((s) => s.name);
    remember(SOURCES, this.sources);
    remember(PINNABLE, this.pinnable);
    this.labels = Object.fromEntries(status.sources.map((s) => [s.name, s.label]));
    remember(LABELS, this.labels);
    this.#schedule();
  }

  /** How to show a source: its label from the server, else its name in words. */
  label(name: string): string {
    return this.labels[name] ?? humanize(name);
  }

  /** Check again shortly, e.g. after starting a sync that may not have begun yet. */
  pollSoon(): void {
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => void this.refreshStatus(), 1_500);
  }

  /** Fast while a sync runs, slow while watched, otherwise not at all; never when hidden. */
  #schedule(): void {
    clearTimeout(this.#timer);
    if (document.visibilityState === "hidden") return;
    const wait = this.syncing.length > 0 ? BUSY_MS : this.#watchers > 0 ? IDLE_MS : null;
    if (wait !== null) this.#timer = setTimeout(() => void this.refreshStatus(), wait);
  }
}

export const app = new AppState();
