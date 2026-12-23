import assert from "node:assert/strict";
import { test } from "node:test";
import { linkAttributes, openItem } from "./openLink.ts";

const desktop = { android: false };
const android = { android: true };
const web = { url: "https://notes.example.com/a?b=1" };
const withApp = {
  url: "https://home.example.com/config/entities?more-info-entity-id=light.x",
  app: {
    url: "homeassistant://navigate/config/entities?more-info-entity-id=light.x",
    android_package: "io.example.home",
  },
};
const newTab = (url: string) => ({ href: url, target: "_blank", rel: "noopener" });

test("desktop and iOS open a new tab", () => {
  assert.deepEqual(linkAttributes(withApp, desktop), newTab(withApp.url));
});

test("on Android, an item with an app opens in that app, with the web page as fallback", () => {
  const { href, target } = linkAttributes(withApp, android);
  assert.equal(target, undefined);
  assert.equal(
    href,
    "intent://navigate/config/entities?more-info-entity-id=light.x#Intent;" +
      "scheme=homeassistant;package=io.example.home;" +
      `S.browser_fallback_url=${encodeURIComponent(withApp.url)};end`,
  );
});

test("on Android, every other link is a plain link, never an intent pinned to a browser", () => {
  // A browser package in an intent brings up Android's "Choose activity" picker.
  assert.deepEqual(linkAttributes(web, android), newTab(web.url));
});

test("an app link without a package (older servers) is a plain link", () => {
  const legacy = { ...web, app: { url: web.url, android_package: null } };
  assert.deepEqual(linkAttributes(legacy, android), newTab(web.url));
});

test("an item without a link opens nothing", () => {
  // No window in this test: touching it would throw.
  assert.doesNotThrow(() => openItem({ url: null }, android));
});

test("a page of Findling itself opens in the same window", () => {
  assert.deepEqual(linkAttributes({ url: "/workspaces/?id=w1" }, { android: true }), {
    href: "/workspaces/?id=w1",
  });
  assert.equal(
    linkAttributes({ url: "//other.example.com/" }, { android: false }).target,
    "_blank",
  );
});
