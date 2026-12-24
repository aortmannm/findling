/** Builds the offline copy's search index off the page; answers null, or what went wrong. */

import { build } from "./offlineIndex.ts";

build().then(
  () => postMessage(null),
  (error: unknown) => postMessage(String(error)),
);
