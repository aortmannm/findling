/**
 * Reactive connection state: is the Seekloft server reachable right now?
 *
 * `navigator.onLine` only tells you if the device has *any* network; the server
 * can still be unreachable (VPN down, local network only). This module tracks
 * actual server reachability with a lightweight probe and fast recovery.
 */

import { onApiFetch } from "./http.ts";

const PROBE_PATH = "/api/v1/health";
const PROBE_TIMEOUT_MS = 4_000;
const RETRY_MS = 5_000;

class Connection {
  /** True once a probe or API call confirmed the server is reachable. */
  reachable = $state(false);
  /** True once reachability has been determined at least once. */
  confirmed = $state(false);
  #timer: ReturnType<typeof setTimeout> | undefined;
  #started = false;
  #listeners: Array<() => void> = [];

  start(): void {
    if (this.#started) return;
    this.#started = true;
    onApiFetch(
      () => this.reachedServer(),
      () => this.serverUnreachable(),
    );
    window.addEventListener("online", () => this.#onOnline());
    window.addEventListener("offline", () => this.#onOffline());
    if (navigator.onLine) {
      void this.probe();
    } else {
      this.confirmed = true;
    }
  }

  /** Not known to be down: before the first probe answers, try the server. */
  get maybeReachable(): boolean {
    return this.reachable || !this.confirmed;
  }

  /** Something reached the server successfully — no probe needed. */
  reachedServer(): void {
    this.confirmed = true;
    if (!this.reachable) {
      this.reachable = true;
      this.#notify();
    }
    clearTimeout(this.#timer);
  }

  /** A fetch to the server failed with a network error or timeout. */
  serverUnreachable(): void {
    this.confirmed = true;
    if (this.reachable) {
      this.reachable = false;
      this.#notify();
    }
    this.#scheduleRetry();
  }

  /**
   * The server left a request unanswered. Behind a VPN the device claims to be online even
   * in airplane mode, so such a request hangs instead of failing. Taken as unreachable
   * until a probe says otherwise.
   */
  unanswered(): void {
    this.serverUnreachable();
    void this.probe();
  }

  /** Register a callback for when the server becomes reachable again. */
  onReconnect(fn: () => void): () => void {
    this.#listeners.push(fn);
    return () => {
      this.#listeners = this.#listeners.filter((f) => f !== fn);
    };
  }

  async probe(): Promise<boolean> {
    clearTimeout(this.#timer);
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
      const response = await fetch(PROBE_PATH, {
        signal: controller.signal,
        credentials: "same-origin",
      });
      clearTimeout(timer);
      if (response.ok) {
        this.reachedServer();
        return true;
      }
      this.serverUnreachable();
      return false;
    } catch {
      this.serverUnreachable();
      return false;
    }
  }

  #onOnline(): void {
    void this.probe();
  }

  #onOffline(): void {
    this.confirmed = true;
    this.reachable = false;
    this.#notify();
    clearTimeout(this.#timer);
  }

  #scheduleRetry(): void {
    clearTimeout(this.#timer);
    this.#timer = setTimeout(() => void this.probe(), RETRY_MS);
  }

  #notify(): void {
    if (this.reachable) {
      for (const fn of this.#listeners) fn();
    }
  }
}

export const connection = new Connection();
