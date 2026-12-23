/**
 * Workspaces at a phone viewport, against a faked API: collect a hit, save a search,
 * search inside the workspace, edit its texts.
 *
 * Run after build:  npx playwright test tests/workspaces.e2e.ts --trace off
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

const HITS = ["CV_2026", "Interview invitation", "Unrelated bill"].map((title, n) => ({
  source: "files",
  id: `dir/${n}`,
  kind: n === 1 ? "email" : "file",
  type_label: "PDF",
  file_type: "pdf",
  doc_type: null,
  title,
  snippet: `Invented <mark>text</mark> of ${title}`,
  url: `https://files.example.com/${n}`,
  updated: "2026-03-01T10:00:00Z",
  date: "2026-03-01T10:00:00Z",
  score: 0.9 - n / 10,
}));

interface Fake {
  id: string;
  name: string;
  job_url: string;
  job_ad: string;
  notes: string;
  created_at: number;
  updated_at: number;
  items: { source: string; id: string; role: string; title: string; added_at: number }[];
  searches: { id: string; name: string; params: string }[];
}

let workspaces: Fake[] = [];
/** The parameters of every search request. */
let searches: URLSearchParams[] = [];

function fake(name: string): Fake {
  const id = `w${workspaces.length + 1}`;
  const empty = { job_url: "", job_ad: "", notes: "", items: [], searches: [] };
  return { id, name, ...empty, created_at: 0, updated_at: 0 };
}

async function workspaceApi(route: Route, path: string): Promise<void> {
  const method = route.request().method();
  const [id, part] = path.split("/").filter(Boolean);
  if (!id) {
    if (method === "GET") return route.fulfill({ json: workspaces });
    workspaces.unshift(fake(route.request().postDataJSON().name));
    return route.fulfill({ status: 201, json: workspaces[0] });
  }
  const found = workspaces.find((w) => w.id === id);
  if (!found) return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
  if (method === "DELETE" && !part) {
    workspaces = workspaces.filter((w) => w !== found);
    return route.fulfill({ status: 204 });
  }
  const body = method === "DELETE" ? null : route.request().postDataJSON();
  if (part === "items") {
    const title = HITS.find((h) => h.id === body.id)?.title ?? "";
    found.items = found.items.filter((i) => i.id !== body.id);
    found.items.push({ ...body, title, added_at: 0 });
  } else if (part === "searches") found.searches.push({ id: "s1", ...body });
  else Object.assign(found, body);
  return route.fulfill({ json: found });
}

async function handleApi(route: Route): Promise<void> {
  const url = new URL(route.request().url());
  const path = url.pathname.replace("/api/v1", "");
  if (path === "/auth/me") return route.fulfill({ json: { username: "testuser", role: "admin" } });
  if (path === "/health") return route.fulfill({ json: { status: "ok" } });
  if (path === "/status") return route.fulfill({ json: { ok: true, ask: false, sources: [] } });
  if (path.startsWith("/workspaces")) return workspaceApi(route, path.slice("/workspaces".length));
  if (path === "/search") {
    searches.push(url.searchParams);
    const id = url.searchParams.get("workspace");
    const scope = workspaces.find((w) => w.id === id);
    if (id && !scope) return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
    const hits = scope ? HITS.filter((h) => scope.items.some((i) => i.id === h.id)) : HITS;
    const q = url.searchParams.get("q") ?? "";
    const own = scope?.notes && q ? [{ part: "notes", snippet: `<mark>${q}</mark> in notes` }] : [];
    return route.fulfill({
      json: { query: q, took_ms: 9, hits, total: hits.length, workspace_matches: own },
    });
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


test.beforeEach(async ({ page }) => {
  workspaces = [];
  searches = [];
  await page.route("**/api/v1/**", handleApi);
});

async function noOverflow(page: Page): Promise<void> {
  const width = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(width).toBeLessThanOrEqual(320);
}

test("from a new workspace to a search inside it", async ({ page }) => {
  await page.goto(`${baseUrl}/workspaces/`);
  await page.getByLabel("Name of the new workspace").fill("Example Corp");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { name: "Example Corp" })).toBeVisible();
  await noOverflow(page);

  await page.getByRole("link", { name: "search for it" }).click();
  await page.getByRole("searchbox").fill("text");
  const cv = page.locator("li.hit", { hasText: "CV_2026" });
  await cv.getByRole("button", { name: "Add to workspace" }).click();
  await expect(cv.getByLabel("Add as")).toHaveValue("cv");
  await noOverflow(page);
  await cv.getByRole("button", { name: "Add", exact: true }).click();
  await expect(cv.getByLabel("Add as")).toHaveCount(0);
  expect(workspaces[0]?.items).toMatchObject([{ id: "dir/0", role: "cv" }]);

  await page.getByRole("button", { name: "Save search" }).click();
  await noOverflow(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved in Example Corp")).toBeVisible();
  expect(workspaces[0]?.searches).toMatchObject([{ name: "text", params: "q=text" }]);

  await expect(page).toHaveURL(/q=text/); // typing reaches the URL after a pause
  await page.getByLabel("Search in").selectOption({ label: "Only in Example Corp" });
  await expect(page.locator("li.hit")).toHaveCount(1);
  expect(searches.at(-1)?.get("workspace")).toBe("w1");
  await expect(page).toHaveURL(/workspace=w1/);
  // Back leaves the workspace again.
  await page.goBack();
  await expect(page.locator("li.hit")).toHaveCount(3);
});

test("texts are saved, found, and not lost by leaving", async ({ page }) => {
  workspaces = [{ ...fake("Example Corp"), job_ad: "Baker" }];
  await page.goto(`${baseUrl}/workspaces/?id=w1`);
  await page.getByLabel("Company notes").fill("Friendly");
  page.once("dialog", (dialog) => dialog.dismiss());
  await page.getByRole("link", { name: "All workspaces" }).click();
  await expect(page.getByLabel("Company notes")).toHaveValue("Friendly");
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("button", { name: "Save", exact: true })).toBeDisabled();
  expect(workspaces[0]).toMatchObject({ notes: "Friendly", job_ad: "Baker" });

  await page.getByRole("button", { name: "Search in it" }).click();
  await expect(page.getByText("Nothing in this workspace yet")).toBeVisible();
  await page.getByRole("searchbox").fill("Friendly");
  await expect(page.getByRole("link", { name: "Company notes" })).toBeVisible();
});

test("an item gone from the index is named, and a deleted workspace says so", async ({ page }) => {
  const gone = { source: "files", id: "gone", role: "email", title: "Old mail", added_at: 0 };
  workspaces = [{ ...fake("Example Corp"), items: [gone] }];
  await page.goto(`${baseUrl}/workspaces/?id=w1`);
  await expect(page.getByText("no longer in the index")).toBeVisible();
  page.once("dialog", (dialog) => dialog.accept());
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  await expect(page.getByText("No workspaces yet.")).toBeVisible();
  await page.goto(`${baseUrl}/?q=text&workspace=w1`);
  await expect(page.getByText("This workspace no longer exists.")).toBeVisible();
  await expect(page.locator("li.hit")).toHaveCount(0);
});
