/// <reference no-default-lib="true"/>
/// <reference lib="esnext" />
/// <reference lib="webworker" />
/// <reference types="@sveltejs/kit" />

// Keeps the app itself available offline. Data lives in IndexedDB (see lib/offline.ts)
// and the query model in transformers.js's own cache; the shell is cached here, and the
// ONNX runtime in a cache that survives updates (see lib/caches.ts).

import { version } from "$app/env";
import { assets, immutable, prerendered } from "$app/manifest";
import { networkOrCached, RUNTIME_CACHE, shellCache, staleCaches } from "../lib/caches.ts";

const sw = self as unknown as ServiceWorkerGlobalScope;
const CACHE = shellCache(version);
// Paths are relative to the base path, which is "/" here.
// The ONNX runtime (tens of MB) is left out: only offline search by meaning needs it,
// and it is cached on first use (served from cache, refreshed in the background, and
// kept across updates).
const isRuntime = (path: string): boolean => path.startsWith("/ort/") || path.endsWith(".wasm");
const SHELL = [...immutable, ...assets, ...prerendered]
  .map((f) => `/${f.path.replace(/^\//, "")}`)
  .filter((path) => !isRuntime(path));

sw.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE)
      .then((cache) => cache.addAll(SHELL))
      .then(() => sw.skipWaiting()),
  );
});

sw.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) => Promise.all(staleCaches(keys, CACHE).map((k) => caches.delete(k))))
      .then(() => sw.clients.claim()),
  );
});

sw.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // live data: never from this cache
  if (isRuntime(url.pathname)) {
    const fresh = refreshRuntime(event.request);
    event.waitUntil(fresh.catch(() => undefined));
    event.respondWith(caches.match(event.request).then((hit) => hit ?? fresh));
    return;
  }
  // Build output with a hash in its name never changes: from the cache, no round trip.
  if (url.pathname.startsWith("/_app/immutable/")) {
    event.respondWith(caches.match(event.request).then((hit) => hit ?? fetchAndKeep(event)));
    return;
  }
  // Pages and the rest: network first (fresh after an update), but a slow network
  // waits at most NETWORK_WAIT_MS before the cached copy answers; offline, the cache.
  event.respondWith(networkFirst(event));
});

/** How long a page waits for the network before the cached copy is shown. */
const NETWORK_WAIT_MS = 1_500;

async function networkFirst(event: FetchEvent): Promise<Response> {
  const navigate = event.request.mode === "navigate";
  const fresh = navigate ? fetchOrReject(event) : fetchAndKeep(event);
  event.waitUntil(fresh.catch(() => undefined));
  const cached = async (): Promise<Response | undefined> =>
    (await caches.match(event.request)) ?? (navigate ? await caches.match("/") : undefined);
  return networkOrCached(fresh, cached, NETWORK_WAIT_MS).catch(() => Response.error());
}

/**
 * Fetch and cache a navigation request; reject on non-OK responses (403 from a
 * reverse proxy, 502/504 from an overloaded server) so the cached shell is shown
 * instead of an error page the user can't escape.
 */
async function fetchOrReject(event: FetchEvent): Promise<Response> {
  const response = await fetch(event.request);
  if (response.ok) {
    const copy = response.clone();
    void caches.open(CACHE).then((cache) => cache.put(event.request, copy));
    return response;
  }
  throw new Error(`${response.status}`);
}

/** Fetch from the network and keep a successful answer in the shell cache. */
async function fetchAndKeep(event: FetchEvent): Promise<Response> {
  const response = await fetch(event.request);
  if (response.ok) {
    const copy = response.clone();
    void caches.open(CACHE).then((cache) => cache.put(event.request, copy));
  }
  return response;
}

/** Fetch an ONNX runtime file and keep it in the cache that survives updates. */
async function refreshRuntime(request: Request): Promise<Response> {
  const response = await fetch(request);
  if (response.ok) {
    const cache = await caches.open(RUNTIME_CACHE);
    await cache.put(request, response.clone());
  }
  return response;
}
