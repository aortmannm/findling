import assert from "node:assert/strict";
import { test } from "node:test";
import { linkAttributes, openItem } from "./openLink.ts";

const desktop = { android: false, standalone: false };
const androidTab = { android: true, standalone: false };
const androidApp = { android: true, standalone: true };
const web = { url: "https://notes.example.com/a?b=1" };
const withApp = {
  url: "https://home.example.com/config/entities?more-info-entity-id=light.x",
  app: {
    url: "homeassistant://navigate/config/entities?more-info-entity-id=light.x",
    android_package: "io.example.home",
  },
};

test("desktop and iOS open a new tab", () => {
  assert.deepEqual(linkAttributes(withApp, desktop), {
    href: withApp.url,
    target: "_blank",
    rel: "noopener",
  });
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

test("the installed app hands other links to Chrome instead of an in-app tab", () => {
  assert.equal(
    linkAttributes(web, androidApp).href,
    "intent://notes.example.com/a?b=1#Intent;scheme=https;package=com.android.chrome;" +
      `S.browser_fallback_url=${encodeURIComponent(web.url)};end`,
  );
});

test("a Chrome tab on Android already opens links in a new tab", () => {
  assert.deepEqual(linkAttributes(web, androidTab), {
    href: web.url,
    target: "_blank",
    rel: "noopener",
  });
});

test("only web links are handed on; anything else is left as it is", () => {
  const blob = { url: "blob:https://findling.example/1234" };
  assert.equal(linkAttributes(blob, androidApp).href, blob.url);
});

test("a service whose web app is installed keeps its plain link, which that app opens", () => {
  const recipe = {
    url: "https://recipes.example.com/r/1",
    app: { url: "https://recipes.example.com/r/1", android_package: null },
  };
  for (const platform of [androidApp, androidTab, desktop]) {
    assert.deepEqual(linkAttributes(recipe, platform), {
      href: recipe.url,
      target: "_blank",
      rel: "noopener",
    });
  }
});

test("an item without a link opens nothing", () => {
  // No window in this test: touching it would throw.
  assert.doesNotThrow(() => openItem({ url: null }, androidApp));
});
