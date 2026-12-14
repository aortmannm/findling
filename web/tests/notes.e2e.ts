/**
 * End-to-end tests for the Notes feature at a phone viewport.
 *
 * Run after build:  npx playwright test tests/notes.e2e.ts --trace off
 * Or via:           npm run test:e2e
 */
import { createReadStream, existsSync, mkdirSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, resolve } from "node:path";
import { test, expect, type Page, type Route } from "@playwright/test";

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

const SCREENSHOT_DIR = existsSync("/mnt/project-files/notes-screenshots")
  ? "/mnt/project-files/notes-screenshots"
  : resolve(import.meta.dirname, "../test-screenshots");

mkdirSync(SCREENSHOT_DIR, { recursive: true });

interface ServerNote {
  id: string;
  title: string;
  items: Array<{ text: string; checked: boolean }>;
  pinned: boolean;
  created_at: number;
  updated_at: number;
}

let serverNotes: ServerNote[] = [];

function resetServer(): void {
  serverNotes = [];
}

async function handleNoteApi(route: Route): Promise<void> {
  const url = new URL(route.request().url());
  const path = url.pathname.replace("/api/v1/notes", "");
  const method = route.request().method();

  if (path === "" && method === "GET") {
    return route.fulfill({ json: serverNotes });
  }
  if (path === "" && method === "POST") {
    const body = route.request().postDataJSON();
    const existing = serverNotes.findIndex((n) => n.id === body.id);
    const now = Date.now() / 1000;
    const note: ServerNote = {
      id: body.id ?? Math.random().toString(36).slice(2, 10),
      title: body.title ?? "",
      items: body.items ?? [],
      pinned: body.pinned ?? false,
      created_at: existing >= 0 ? (serverNotes[existing]?.created_at ?? now) : now,
      updated_at: now,
    };
    if (existing >= 0) {
      serverNotes[existing] = note;
    } else {
      serverNotes.push(note);
    }
    return route.fulfill({ status: 201, json: note });
  }
  if (path.startsWith("/sync")) {
    return route.fulfill({ json: { notes: serverNotes, deleted: [] } });
  }
  if (path === "/suggestions") {
    const texts = new Set<string>();
    for (const n of serverNotes) for (const i of n.items) texts.add(i.text);
    return route.fulfill({ json: [...texts] });
  }
  const noteId = path.slice(1);
  if (method === "PUT") {
    const body = route.request().postDataJSON();
    const idx = serverNotes.findIndex((n) => n.id === noteId);
    if (idx < 0) return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
    const note = serverNotes[idx]!;
    if (body.title !== undefined) note.title = body.title;
    if (body.items !== undefined) note.items = body.items;
    if (body.pinned !== undefined) note.pinned = body.pinned;
    note.updated_at = Date.now() / 1000;
    return route.fulfill({ json: note });
  }
  if (method === "DELETE") {
    serverNotes = serverNotes.filter((n) => n.id !== noteId);
    return route.fulfill({ status: 204 });
  }
  if (method === "GET") {
    const note = serverNotes.find((n) => n.id === noteId);
    if (!note) return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
    return route.fulfill({ json: note });
  }
  return route.fulfill({ status: 404 });
}

async function handleOtherApi(route: Route): Promise<void> {
  const path = new URL(route.request().url()).pathname;
  if (path === "/api/v1/auth/me") {
    return route.fulfill({ json: { username: "testuser", role: "admin" } });
  }
  if (path === "/api/v1/status") {
    return route.fulfill({ json: { ok: true, sources: [] } });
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
  await new Promise<void>((done) =>
    server.listen(0, "127.0.0.1", () => done()),
  );
  baseUrl = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
});

test.afterAll(() => {
  server?.close();
});

test.beforeEach(() => {
  resetServer();
});

test.use({
  viewport: { width: 412, height: 915 },
  deviceScaleFactor: 2,
  hasTouch: true,
  colorScheme: "light",
  serviceWorkers: "block",
  timezoneId: "UTC",
  locale: "en-US",
});

async function handleApi(route: Route): Promise<void> {
  const path = new URL(route.request().url()).pathname;
  if (path.startsWith("/api/v1/notes")) return handleNoteApi(route);
  return handleOtherApi(route);
}

async function setupPage(page: Page): Promise<void> {
  await page.route("**/api/v1/**", handleApi);
  await page.goto(`${baseUrl}/notes`);
  await page.waitForLoadState("networkidle");
}

async function createNote(page: Page, title: string): Promise<void> {
  await page.fill('input[placeholder="New note title…"]', title);
  await page.locator("form button[type='submit']").first().click();
  await expect(page.locator(".card", { hasText: title })).toBeVisible({ timeout: 3000 });
}

async function addItem(card: ReturnType<Page["locator"]>, text: string): Promise<void> {
  const input = card.locator('input[placeholder="Add item…"]');
  await input.fill(text);
  await input.press("Enter");
  await expect(input).toHaveValue("", { timeout: 2000 });
}

test("create two notes and add 5 items to first via Enter — focus stays", async ({ page }) => {
  await setupPage(page);
  await createNote(page, "Shopping");
  await createNote(page, "Tasks");
  await expect(page.locator(".card")).toHaveCount(2);

  const shoppingCard = page.locator(".card", { hasText: "Shopping" });
  for (const item of ["Milk", "Bread", "Eggs", "Butter", "Cheese"]) {
    await addItem(shoppingCard, item);
  }

  await expect(shoppingCard.locator(".item")).toHaveCount(5, { timeout: 5000 });
  await page.screenshot({ path: join(SCREENSHOT_DIR, "01-two-notes-with-items.png") });
});

test("next title typed while the previous note saves is kept", async ({ page }) => {
  // Hold every IndexedDB commit for a while, as a busy sync transaction does.
  await page.addInitScript(() => {
    const add = IDBTransaction.prototype.addEventListener;
    IDBTransaction.prototype.addEventListener = function (
      this: IDBTransaction,
      type: string,
      listener: EventListenerOrEventListenerObject,
      options?: boolean | AddEventListenerOptions,
    ) {
      if (type === "complete" && typeof listener === "function") {
        const late = function (this: IDBTransaction, ev: Event) {
          setTimeout(() => listener.call(this, ev), 1000);
        };
        return add.call(this, type, late, options);
      }
      return add.call(this, type, listener, options);
    };
  });
  await setupPage(page);
  const titleInput = page.locator('input[placeholder="New note title…"]');
  await titleInput.fill("First");
  await page.locator("form button[type='submit']").first().click();
  await expect(page.locator(".card", { hasText: "First" })).toBeVisible({ timeout: 3000 });
  await titleInput.fill("Second");
  await page.waitForTimeout(1500);
  await expect(titleInput).toHaveValue("Second");
});

test("reload preserves all items", async ({ page }) => {
  await setupPage(page);
  await createNote(page, "Groceries");
  await createNote(page, "Errands");

  const groceriesCard = page.locator(".card", { hasText: "Groceries" });
  for (const item of ["Apples", "Bananas", "Oranges"]) {
    await addItem(groceriesCard, item);
  }
  await expect(groceriesCard.locator(".item")).toHaveCount(3, { timeout: 5000 });

  // Wait for sync to complete
  await page.waitForTimeout(1500);

  await page.reload();
  await page.waitForLoadState("networkidle");
  await expect(page.locator(".card", { hasText: "Groceries" }).locator(".item")).toHaveCount(3, { timeout: 5000 });

  await page.screenshot({ path: join(SCREENSHOT_DIR, "02-after-reload.png") });
});

test("check and uncheck persists after reload", async ({ page }) => {
  await setupPage(page);
  await createNote(page, "List");

  const card = page.locator(".card").first();
  for (const item of ["Alpha", "Beta"]) {
    await addItem(card, item);
  }
  await expect(card.locator(".item")).toHaveCount(2, { timeout: 5000 });

  // Click the checkbox (not .check() which double-fires inside a label)
  await card.locator('.item input[type="checkbox"]').first().click();
  await expect(card.locator(".checked-toggle")).toBeVisible({ timeout: 3000 });

  await page.waitForTimeout(1000);
  await page.reload();
  await page.waitForLoadState("networkidle");

  await expect(page.locator(".card").first().locator(".checked-toggle")).toBeVisible({ timeout: 5000 });
  await page.screenshot({ path: join(SCREENSHOT_DIR, "03-checked-persists.png") });
});

test("add items via + button", async ({ page }) => {
  await setupPage(page);
  await createNote(page, "Buttons");

  const card = page.locator(".card").first();
  const addInput = card.locator('input[placeholder="Add item…"]');
  await addInput.fill("Via button");
  await card.locator(".add-item-btn").click();
  await expect(card.locator(".item")).toHaveCount(1, { timeout: 3000 });
  await expect(card.locator(".item")).toContainText("Via button");
});

test("suggestion dropdown visible inside viewport", async ({ page }) => {
  await setupPage(page);
  await createNote(page, "Note A");

  const card = page.locator(".card").first();
  await addItem(card, "Bananas");
  await expect(card.locator(".item")).toHaveCount(1, { timeout: 3000 });

  // Check it, so it moves to the collapsed section
  await card.locator('.item input[type="checkbox"]').first().click();
  await expect(card.locator(".checked-toggle")).toBeVisible({ timeout: 3000 });

  // Type a near-match
  const addInput = card.locator('input[placeholder="Add item…"]');
  await addInput.fill("Banan");
  await expect(card.locator(".suggestions")).toBeVisible({ timeout: 3000 });

  const viewport = page.viewportSize();
  if (viewport) {
    const sugBox = await card.locator(".suggestions").boundingBox();
    expect(sugBox).toBeTruthy();
    if (sugBox) {
      expect(sugBox.y + sugBox.height).toBeLessThanOrEqual(viewport.height);
    }
  }
  await page.screenshot({ path: join(SCREENSHOT_DIR, "04-suggestion-visible.png") });
});

test("offline add then online sync survives reload", async ({ page, context }) => {
  await setupPage(page);
  await createNote(page, "Offline Test");
  const card = page.locator(".card", { hasText: "Offline Test" });

  // Wait for initial sync to push the create
  await page.waitForTimeout(1500);

  await context.setOffline(true);

  for (const item of ["Offline A", "Offline B"]) {
    await addItem(card, item);
  }
  await expect(card.locator(".item")).toHaveCount(2, { timeout: 3000 });

  // Items are in IDB while offline. Go online and wait for sync.
  await context.setOffline(false);
  await page.waitForTimeout(2000);

  // Reload — IDB + server should both have 2 items by now
  await page.reload();
  await page.waitForLoadState("networkidle");

  await expect(page.locator(".card", { hasText: "Offline Test" }).locator(".item")).toHaveCount(2, { timeout: 5000 });
  await page.screenshot({ path: join(SCREENSHOT_DIR, "05-offline-sync.png") });
});

for (const width of [320, 375, 414, 768, 1280]) {
  test(`no horizontal overflow at ${width}px with long content`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    const long = "https://example.com/" + "a".repeat(120);
    const now = Date.now() / 1000;
    serverNotes = [
      {
        id: "long1",
        title: "Supercalifragilisticexpialidocious-" + "x".repeat(80),
        items: [
          { text: long, checked: false },
          { text: "Pneumonoultramicroscopicsilicovolcanoconiosis".repeat(3), checked: false },
          { text: long, checked: true },
        ],
        pinned: false,
        created_at: now,
        updated_at: now,
      },
    ];
    await setupPage(page);
    await expect(page.locator(".card")).toHaveCount(1, { timeout: 3000 });
    await page.locator(".checked-toggle").click();
    const overflow = await page.evaluate(() => {
      const docWidth = document.documentElement.clientWidth;
      const wide = [...document.querySelectorAll("main *")]
        .filter((el) => el.getBoundingClientRect().right > docWidth + 0.5)
        .map((el) => `${el.tagName}.${el.className}`);
      return { scroll: document.documentElement.scrollWidth, client: docWidth, wide };
    });
    await page.screenshot({ path: join(SCREENSHOT_DIR, `overflow-${width}.png`) });
    expect(overflow.wide).toEqual([]);
    expect(overflow.scroll).toBeLessThanOrEqual(overflow.client);
  });
}
