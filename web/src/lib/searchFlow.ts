/**
 * Where a search is answered: the server when it can, the offline copy when it can't.
 * Kept free of UI state so the decisions are easy to test.
 */

import { type SearchResult, ServerError } from "./api.ts";

export type Mode = "server" | "offline";

export interface Answer {
  result: SearchResult;
  mode: Mode;
}

export interface Sources {
  server: (query: string, signal: AbortSignal) => Promise<SearchResult>;
  local: (query: string) => Promise<SearchResult>;
  /** An offline copy with items exists on this device. */
  hasLocal: () => boolean;
  online: () => boolean;
  /** The server isn't known to be down (a real network failure, not an abort). */
  reachable: () => boolean;
  /** Give the server this long; a phone in a dead spot must not wait forever. */
  timeoutMs: number;
  /** The server gave no answer in time: the next search shouldn't wait for it again. */
  onTimeout: () => void;
}

export const SERVER_TIMEOUT_MS = 3_000;
/** With an offline copy to fall back to, waiting any longer isn't worth it. */
export const FALLBACK_TIMEOUT_MS = 1_500;

/**
 * Search the server, falling back to the offline copy; rejects with AbortError if `signal`
 * fires. An offline answer's time counts from `started`, the wait for the server included.
 */
export async function searchAnywhere(
  query: string,
  sources: Sources,
  signal?: AbortSignal,
  started = performance.now(),
): Promise<Answer> {
  if ((!sources.online() || !sources.reachable()) && sources.hasLocal())
    return local(query, sources, started, signal);
  const timeout = new AbortController();
  const timer = setTimeout(() => timeout.abort(), sources.timeoutMs);
  const combined = signal ? AbortSignal.any([signal, timeout.signal]) : timeout.signal;
  try {
    return { result: await sources.server(query, combined), mode: "server" };
  } catch (error) {
    if (signal?.aborted) throw abortError();
    if (timeout.signal.aborted) sources.onTimeout();
    if (!unreachable(error, timeout.signal) || !sources.hasLocal()) throw error;
    return local(query, sources, started, signal);
  } finally {
    clearTimeout(timer);
  }
}

/** The server couldn't be reached or the proxy in front of it gave up. */
function unreachable(error: unknown, timeout: AbortSignal): boolean {
  if (timeout.aborted) return true;
  if (error instanceof TypeError) return true; // fetch: no network, DNS, TLS
  // 403: a reverse proxy (NPM) blocks access from outside the allowed network.
  return error instanceof ServerError && (error.status >= 500 || error.status === 403);
}

async function local(
  query: string,
  sources: Sources,
  started: number,
  signal?: AbortSignal,
): Promise<Answer> {
  const result = await sources.local(query);
  if (signal?.aborted) throw abortError();
  return { result: { ...result, took_ms: performance.now() - started }, mode: "offline" };
}

function abortError(): DOMException {
  return new DOMException("The search was replaced by a newer one.", "AbortError");
}

/** `promise`'s value, or undefined if it takes longer than `ms`. */
export function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T | undefined> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<undefined>((resolve) => {
    timer = setTimeout(() => resolve(undefined), ms);
  });
  return Promise.race([promise, late]).finally(() => clearTimeout(timer));
}
