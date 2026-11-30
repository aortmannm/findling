/**
 * What every signed-in page shares: who is signed in and which sources exist.
 * Loaded once by the app shell; pages read it instead of fetching it again.
 */

import { apiFetch, type Me, me } from "./http.ts";

interface StatusSource {
  name: string;
  has_originals: boolean;
}

const SOURCES = "recallo.sources";
const PINNABLE = "recallo.pinnable";

function remembered(key: string): string[] {
  try {
    return JSON.parse(localStorage.getItem(key) ?? "[]") as string[];
  } catch {
    return [];
  }
}

function remember(key: string, value: string[]): void {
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
  canAsk = $state(false);
  isAdmin = $derived(this.account?.role === "admin");
  #started = false;

  /** Load once per page load; later calls do nothing. */
  start(): void {
    if (this.#started) return;
    this.#started = true;
    void me().then((m) => {
      this.account = m;
      if (m?.must_enroll && location.pathname !== "/account/") location.assign("/account/");
    });
    void this.refreshStatus();
  }

  async refreshStatus(): Promise<void> {
    try {
      const response = await apiFetch("/api/v1/status");
      if (!response.ok) return;
      const status = (await response.json()) as { ask: boolean; sources: StatusSource[] };
      this.canAsk = status.ask;
      this.sources = status.sources.map((s) => s.name);
      this.pinnable = status.sources.filter((s) => s.has_originals).map((s) => s.name);
      remember(SOURCES, this.sources);
      remember(PINNABLE, this.pinnable);
    } catch {
      // offline: keep what we knew
    }
  }
}

export const app = new AppState();
