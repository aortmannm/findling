import assert from "node:assert/strict";
import { test } from "node:test";
import { sourceColor } from "./ui/sourceColor.ts";

test("configured sources get distinct colours", () => {
  const known = [
    "immich",
    "paperless",
    "nextcloud",
    "mealie",
    "homeassistant",
    "homepage",
    "notes",
    "recipes",
  ];
  const colours = known.map((name) => sourceColor(name, known));
  assert.equal(new Set(colours).size, known.length);
});

test("a source keeps its colour regardless of who asks", () => {
  const known = ["paperless", "nextcloud"];
  assert.equal(sourceColor("nextcloud", known), sourceColor("nextcloud", [...known]));
});

test("an unknown source still gets a stable palette colour", () => {
  const colour = sourceColor("offline-only", []);
  assert.match(colour, /^var\(--s[1-8]\)$/);
  assert.equal(colour, sourceColor("offline-only", ["other"]));
});
