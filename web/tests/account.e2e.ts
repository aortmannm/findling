/**
 * End-to-end test for creating an API token with several scopes.
 *
 * Run after build:  npx playwright test tests/account.e2e.ts --trace off
 */
import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, resolve } from "node:path";
import { test, expect, type Route } from "@playwright/test";

const BUILD = resolve(import.meta.dirname, "../build");
const TYPES: Record<string, string> = {
  ".html": "text/html",
  ".js": "text/javascript",
  ".css": "text/css",
  ".svg": "image/svg+xml",
  ".json": "application/json",
  ".webmanifest": "application/manifest+json",
  ".wasm": "application/wasm",
};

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

test.use({ serviceWorkers: "block", timezoneId: "UTC", locale: "en-US" });

test("a new token gets every ticked scope", async ({ page }) => {
  let created: { name: string; scopes: string[] } | null = null;
  await page.route("**/api/v1/**", async (route: Route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (path === "/api/v1/auth/me") {
      return route.fulfill({ json: { username: "testuser", role: "user", must_enroll: false } });
    }
    if (path === "/api/v1/auth/tokens" && method === "POST") {
      created = route.request().postDataJSON();
      return route.fulfill({ status: 201, json: { token: "fl_example" } });
    }
    if (path === "/api/v1/auth/tokens" || path === "/api/v1/auth/sessions") {
      return route.fulfill({ json: [] });
    }
    if (path === "/api/v1/status") return route.fulfill({ json: { ok: true, sources: [] } });
    return route.fulfill({ status: 404, json: { error: { code: "not_found" } } });
  });
  await page.goto(`${baseUrl}/account`);

  const search = page.getByRole("checkbox", { name: "search" });
  const offline = page.getByRole("checkbox", { name: "offline" });
  await expect(search).toBeChecked();
  await offline.check();
  await expect(search).toBeChecked();
  await expect(offline).toBeChecked();

  await page.getByLabel("Name").fill("script");
  await page.getByRole("button", { name: "Create token" }).click();
  await expect.poll(() => created?.scopes.toSorted()).toEqual(["offline", "search"]);
});
