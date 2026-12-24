/**
 * The Offline page while the copy downloads: the count rises with every page, and a
 * request that hangs is continued without reopening the app. And searching when the server
 * stops answering, as in airplane mode behind a VPN.
 *
 * Run after build:  npx playwright test tests/offline.e2e.ts --trace off
 */
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, resolve } from "node:path";
import { expect, test } from "@playwright/test";

const BUILD = resolve(import.meta.dirname, "../build");
const TYPES: Record<string, string> = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".json": "application/json",
};

let server: Server;
let baseUrl: string;

test.beforeAll(async () => {
  if (!existsSync(join(BUILD, "index.html"))) throw new Error("run `npm run build` first");
  server = createServer((req, res) => {
    let file = join(BUILD, new URL(req.url ?? "/", "http://x").pathname);
    if (existsSync(file) && statSync(file).isDirectory()) file = join(file, "index.html");
    if (!file.startsWith(BUILD) || !existsSync(file)) file = join(BUILD, "index.html");
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
    createReadStream(file).pipe(res);
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", () => done()));
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(() => {
  server?.close();
});

test.use({ viewport: { width: 412, height: 915 }, serviceWorkers: "block", locale: "en-US" });

const bundle = (seq: number, ids: string[], remaining: number) => ({
  format: 1,
  epoch: "e1",
  user: "u1",
  sources: ["notes"],
  seq,
  model: "m",
  items: ids.map((id) => ({
    source: "notes",
    id,
    kind: "note",
    title: `Note ${id}`,
    text: "",
    url: null,
    updated: "2026-01-01T00:00:00Z",
    tags: [],
    vector: "",
  })),
  deleted: [],
  more: remaining > 0,
  remaining,
});

test("shows the running download and continues after a request hangs", async ({ page }) => {
  let dropped = false;
  let onDropped = (): void => {};
  const hanging = new Promise<void>((resolve) => {
    onDropped = resolve;
  });
  await page.clock.install();
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/auth/me")
      return route.fulfill({ json: { username: "testuser", role: "admin" } });
    if (url.pathname === "/api/v1/status") return route.fulfill({ json: { ok: true, sources: [] } });
    if (url.pathname === "/api/v1/health") return route.fulfill({ json: { ok: true } });
    if (url.pathname === "/api/v1/offline/bundle") {
      if (url.searchParams.get("since") === "0")
        return route.fulfill({ json: bundle(2, ["a", "b"], 1) });
      if (!dropped) {
        dropped = true;
        return onDropped(); // the first request for the second page is never answered
      }
      return route.fulfill({ json: bundle(3, ["c"], 0) });
    }
    return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
  });
  await page.goto(`${baseUrl}/offline/`);

  const main = page.locator("main");
  await expect(main.getByText("2 items stored, 1 to go")).toBeVisible();
  await expect(main.getByRole("progressbar", { name: "Offline copy download" })).toHaveAttribute(
    "aria-valuenow",
    "2",
  );

  await hanging;
  await page.clock.fastForward(21_000); // the hanging request is given up
  await expect(main.getByText("Offline copy on this device: 2 items")).toBeVisible();
  await page.clock.fastForward(6_000); // and tried again
  await expect(main.getByText("Offline copy on this device: 3 items")).toBeVisible();
});

test("only the first search waits for a server that no longer answers", async ({ page }) => {
  let hanging = false;
  let searches = 0;
  await page.route("**/api/v1/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/v1/search") searches++;
    if (hanging) return; // never answered
    if (url.pathname === "/api/v1/auth/me")
      return route.fulfill({ json: { username: "testuser", role: "admin" } });
    if (url.pathname === "/api/v1/status") return route.fulfill({ json: { ok: true, sources: [] } });
    if (url.pathname === "/api/v1/health") return route.fulfill({ json: { ok: true } });
    if (url.pathname === "/api/v1/offline/bundle")
      return route.fulfill({ json: bundle(2, ["bicycle", "kayak"], 0) });
    return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
  });
  const indexBuilt = page
    .waitForEvent("worker", (worker) => worker.url().includes("offlineIndex"))
    .then((worker) => worker.waitForEvent("close"));
  await page.goto(baseUrl);
  await indexBuilt;

  hanging = true;
  const input = page.getByRole("searchbox").or(page.getByRole("combobox")).first();
  await input.fill("bicycle");
  await expect(page.getByText("Note bicycle")).toBeVisible();
  await input.fill("kayak");
  await expect(page.getByText("Note kayak")).toBeVisible({ timeout: 1_000 });
  expect(searches).toBe(1);
});
