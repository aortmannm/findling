/**
 * Regenerate the README screenshots from the built web app and invented demo data.
 *
 *   npm run screenshots          (builds first; writes docs/images/*.png)
 *
 * No server, index or model is needed: the API is answered from scripts/demo.ts,
 * so the pictures are reproducible and never show anyone's real data. Needs a
 * Chromium for Playwright once: `npx playwright-core install chromium-headless-shell`.
 */
import { createReadStream, existsSync, readdirSync, statSync, unlinkSync } from "node:fs";
import { createServer } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, resolve } from "node:path";
import { chromium, type Page, type Route } from "playwright-core";
import { answer, me, search, status } from "./demo.ts";

const BUILD = resolve(import.meta.dirname, "../build");
const OUT = resolve(import.meta.dirname, "../../docs/images");
const QUERY = "contract";

const TYPES: Record<string, string> = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".wasm": "application/wasm",
};

interface Shot {
  file: string;
  width: number;
  height: number;
  scheme: "light" | "dark";
  /** Also ask a question, to show a cited answer next to the results. */
  ask: boolean;
}

const SHOTS: Shot[] = [
  { file: "search-desktop-light.png", width: 1280, height: 800, scheme: "light", ask: true },
  { file: "search-desktop-dark.png", width: 1280, height: 800, scheme: "dark", ask: true },
  { file: "search-phone-light.png", width: 390, height: 760, scheme: "light", ask: false },
  { file: "search-phone-dark.png", width: 390, height: 760, scheme: "dark", ask: false },
];

/** The static build with the single-page fallback, like the real server. */
function serveBuild(): Promise<string> {
  const server = createServer((request, response) => {
    const path = decodeURIComponent(new URL(request.url ?? "/", "http://x").pathname);
    let file = join(BUILD, path);
    if (!file.startsWith(BUILD)) file = BUILD;
    if (existsSync(file) && statSync(file).isDirectory()) file = join(file, "index.html");
    if (!existsSync(file)) file = join(BUILD, "index.html");
    response.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
    createReadStream(file).pipe(response);
  });
  server.unref();
  return new Promise((done) =>
    server.listen(0, "127.0.0.1", () => {
      done(`http://127.0.0.1:${(server.address() as AddressInfo).port}`);
    }),
  );
}

/** Answer the API from the demo data; anything else is "not here". */
function api(route: Route): Promise<void> {
  const url = new URL(route.request().url());
  const path = url.pathname.replace("/api/v1", "");
  if (path === "/status") return route.fulfill({ json: status });
  if (path === "/auth/me") return route.fulfill({ json: me });
  if (path === "/search") {
    const q = url.searchParams.get("q") ?? "";
    return route.fulfill({ json: search(q, url.searchParams.getAll("source")) });
  }
  if (path === "/ask") return route.fulfill({ body: answer, contentType: "application/x-ndjson" });
  return route.fulfill({ status: 404, json: { error: { code: "not_found", message: "demo" } } });
}

async function take(page: Page, base: string, shot: Shot): Promise<void> {
  await page.route("**/api/v1/**", api);
  await page.goto(`${base}/?q=${QUERY}`);
  await page.locator(".hit").first().waitFor();
  if (shot.ask) {
    await page.getByRole("button", { name: "Ask", exact: true }).click();
    await page.locator(".answer-text").filter({ hasText: "six months" }).waitFor();
  }
  await page.locator("input[type=search]").blur();
  await page.screenshot({ path: join(OUT, shot.file), animations: "disabled", caret: "hide" });
  console.log(`docs/images/${shot.file}`);
}

if (!existsSync(join(BUILD, "index.html"))) throw new Error("no web/build: run `npm run build`");
const base = await serveBuild();
const browser = await chromium.launch();
try {
  for (const old of readdirSync(OUT).filter((f) => f.startsWith("search-") && f.endsWith(".png"))) {
    unlinkSync(join(OUT, old));
  }
  for (const shot of SHOTS) {
    const page = await browser.newPage({
      viewport: { width: shot.width, height: shot.height },
      deviceScaleFactor: 2,
      colorScheme: shot.scheme,
      reducedMotion: "reduce",
      serviceWorkers: "block",
      timezoneId: "UTC",
      locale: "en-US",
    });
    await take(page, base, shot);
    await page.close();
  }
} finally {
  await browser.close();
}
