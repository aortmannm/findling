/// <reference no-default-lib="true"/>
/// <reference lib="esnext" />
/// <reference lib="webworker" />
/// <reference types="@sveltejs/kit" />

// Keeps the app itself available offline. Data lives in IndexedDB (see lib/offline.ts)
// and the query model in the browser's model cache, so only the shell is cached here.

import { version } from "$app/env";
import { assets, immutable, prerendered } from "$app/manifest";

const sw = self as unknown as ServiceWorkerGlobalScope;
const CACHE = `recallo-${version}`;
// Paths are relative to the base path, which is "/" here.
// The ONNX runtime (tens of MB) is left out: only offline semantic search needs it,
// and the browser caches it when that is switched on.
const SHELL = [...immutable, ...assets, ...prerendered]
  .map((f) => `/${f.path.replace(/^\//, "")}`)
  .filter((path) => !path.startsWith("/ort/") && !path.endsWith(".wasm"));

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
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
      .then(() => sw.clients.claim()),
  );
});

sw.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin) return;
  if (url.pathname.startsWith("/api/")) return; // live data: never from this cache
  // The app shell: network first (fresh after an update), cache when offline.
  event.respondWith(
    fetch(event.request)
      .then((response) => {
        if (response.ok) {
          const copy = response.clone();
          void caches.open(CACHE).then((cache) => cache.put(event.request, copy));
        }
        return response;
      })
      .catch(
        async () =>
          (await caches.match(event.request)) ?? (await caches.match("/")) ?? Response.error(),
      ),
  );
});
