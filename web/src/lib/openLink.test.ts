import assert from "node:assert/strict";
import { test } from "node:test";
import { detectBrowser, linkAttributes, openItem } from "./openLink.ts";

const CHROME = "com.android.chrome";
const FIREFOX = "org.mozilla.firefox";
const desktop = { android: false, standalone: false, browser: CHROME, running: CHROME };
const androidTab = { android: true, standalone: false, browser: CHROME, running: CHROME };
const androidApp = { android: true, standalone: true, browser: CHROME, running: CHROME };
const web = { url: "https://notes.example.com/a?b=1" };
const withApp = {
  url: "https://home.example.com/config/entities?more-info-entity-id=light.x",
  app: {
    url: "homeassistant://navigate/config/entities?more-info-entity-id=light.x",
    android_package: "io.example.home",
  },
};
const newTab = (url: string) => ({ href: url, target: "_blank", rel: "noopener" });
const inBrowser = (url: string, pkg: string) =>
  `intent://${url.split("://")[1]}#Intent;scheme=https;package=${pkg};` +
  `S.browser_fallback_url=${encodeURIComponent(url)};end`;

test("desktop and iOS open a new tab", () => {
  assert.deepEqual(linkAttributes(withApp, desktop), newTab(withApp.url));
});

test("on Android, an item with an app opens in that app, else in the browser", () => {
  for (const platform of [androidTab, androidApp]) {
    const { href, target } = linkAttributes(withApp, platform);
    assert.equal(target, undefined);
    assert.equal(
      href,
      "intent://navigate/config/entities?more-info-entity-id=light.x#Intent;" +
        "scheme=homeassistant;package=io.example.home;" +
        `S.browser_fallback_url=${encodeURIComponent(withApp.url)};end`,
    );
  }
});

test("the installed app hands every other link to the chosen browser", () => {
  assert.equal(linkAttributes(web, androidApp).href, inBrowser(web.url, CHROME));
  assert.equal(
    linkAttributes(web, { ...androidApp, browser: FIREFOX }).href,
    inBrowser(web.url, FIREFOX),
  );
});

test("a browser tab opens a new tab, unless another browser is chosen", () => {
  assert.deepEqual(linkAttributes(web, androidTab), newTab(web.url));
  assert.equal(
    linkAttributes(web, { ...androidTab, browser: FIREFOX }).href,
    inBrowser(web.url, FIREFOX),
  );
});

test("only web links are handed on; anything else is left as it is", () => {
  const blob = { url: "blob:https://findling.example/1234" };
  assert.equal(linkAttributes(blob, androidApp).href, blob.url);
});

test("an app link without a package (older servers) goes to the browser", () => {
  const legacy = { ...web, app: { url: web.url, android_package: null } };
  assert.equal(linkAttributes(legacy, androidApp).href, inBrowser(web.url, CHROME));
});

test("the browser Findling runs in is recognised from its user agent", () => {
  const ua = (tail: string) =>
    `Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, like Gecko) ${tail}`;
  const chrome = ua("Chrome/131.0 Mobile Safari/537.36");
  assert.equal(detectBrowser(chrome, false), CHROME);
  assert.equal(detectBrowser(chrome, true), "com.brave.browser");
  assert.equal(
    detectBrowser(ua("SamsungBrowser/26.0 Chrome/122.0 Mobile Safari/537.36"), false),
    "com.sec.android.app.sbrowser",
  );
  assert.equal(
    detectBrowser(ua("Chrome/131.0 Mobile Safari/537.36 EdgA/131.0"), false),
    "com.microsoft.emmx",
  );
  assert.equal(
    detectBrowser("Mozilla/5.0 (Android 14; Mobile; rv:133.0) Gecko/133.0 Firefox/133.0", false),
    FIREFOX,
  );
});

test("an item without a link opens nothing", () => {
  // No window in this test: touching it would throw.
  assert.doesNotThrow(() => openItem({ url: null }, androidApp));
});
