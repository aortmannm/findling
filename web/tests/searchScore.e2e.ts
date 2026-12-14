/**
 * Match scores on search results at a phone viewport, against a faked API.
 *
 * Run after build:  npx playwright test tests/searchScore.e2e.ts --trace off
 */
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, resolve } from "node:path";
import { expect, type Page, type Route, test } from "@playwright/test";

const BUILD = resolve(import.meta.dirname, "../build");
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

function hit(id: string, title: string, score: number | null): Record<string, unknown> {
  return {
    source: "paperless",
    id,
    kind: "document",
    type_label: "PDF",
    file_type: "pdf",
    doc_type: "Invoice",
    title,
    snippet: `An invented <mark>invoice</mark> for ${title}`,
    url: `https://paperless.example.com/documents/${id}/`,
    updated: "2025-03-01T10:00:00Z",
    date: "2025-03-01T10:00:00Z",
    score,
  };
}

/** What the faked server answers; set per test. */
let hits: Record<string, unknown>[] = [];

async function handleApi(route: Route): Promise<void> {
  const path = new URL(route.request().url()).pathname;
  if (path === "/api/v1/auth/me") return route.fulfill({ json: { username: "testuser", role: "admin" } });
  if (path === "/api/v1/status") return route.fulfill({ json: { ok: true, sources: [] } });
  if (path === "/api/v1/search") {
    const q = new URL(route.request().url()).searchParams.get("q") ?? "";
    return route.fulfill({ json: { query: q, took_ms: 12, hits, has_more: false, total: hits.length } });
  }
  return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
}

let server: Server;
let baseUrl: string;

test.beforeAll(async () => {
  if (!existsSync(join(BUILD, "index.html"))) throw new Error("run `npm run build` first");
  server = createServer((req, res) => {
    const reqPath = decodeURIComponent(new URL(req.url ?? "/", "http://x").pathname);
    let file = join(BUILD, reqPath);
    if (!file.startsWith(BUILD)) file = BUILD;
    if (existsSync(file) && statSync(file).isDirectory()) file = join(file, "index.html");
    if (!existsSync(file)) file = join(BUILD, "index.html");
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
    createReadStream(file).pipe(res);
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", () => done()));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(() => {
  server?.close();
});

test.use({
  viewport: { width: 320, height: 700 },
  hasTouch: true,
  serviceWorkers: "block",
  timezoneId: "UTC",
  locale: "en-US",
});

async function searchFor(page: Page, query: string): Promise<void> {
  await page.route("**/api/v1/**", handleApi);
  await page.goto(baseUrl);
  await page.getByRole("searchbox").fill(query);
  await expect(page.locator("li.hit").first()).toBeVisible({ timeout: 5000 });
}

test("every hit shows its score as text, in result order, without overflowing", async ({ page }) => {
  hits = [
    hit("1", "Furniture store receipt with a rather long title that has to wrap on a phone", 0.923),
    hit("2", "Kitchen order", 0.6),
    hit("3", "Old bill", 0.05),
  ];
  await searchFor(page, "invoice");
  const scores = page.locator("li.hit .score");
  await expect(scores).toHaveCount(3);
  await expect(scores.nth(0)).toHaveText(/92%\s*match/);
  await expect(scores.nth(1)).toHaveText(/60%\s*match/);
  await expect(scores.nth(2)).toHaveText(/5%\s*match/);
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(320);
  for (let i = 0; i < 3; i++) {
    const box = await scores.nth(i).boundingBox();
    expect(box && box.x + box.width).toBeLessThanOrEqual(320);
  }
});

test("hits without a score (older server) show no score", async ({ page }) => {
  hits = [hit("1", "Kitchen order", null), { ...hit("2", "Old bill", null), score: undefined }];
  await searchFor(page, "invoice");
  await expect(page.locator("li.hit")).toHaveCount(2);
  await expect(page.locator("li.hit .score")).toHaveCount(0);
});

test("the account setting hides scores", async ({ page }) => {
  hits = [hit("1", "Kitchen order", 0.8)];
  await page.addInitScript(() => localStorage.setItem("findling.showScores", "0"));
  await searchFor(page, "invoice");
  await expect(page.locator("li.hit .score")).toHaveCount(0);
});
