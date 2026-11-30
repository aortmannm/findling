import assert from "node:assert/strict";
import { test } from "node:test";
import { type Field, settingsFrom, valuesFrom } from "./schema.ts";

const field = (name: string, kind: Field["kind"], extra: Partial<Field> = {}): Field => ({
  name,
  kind,
  label: name,
  description: "",
  advanced: false,
  required: false,
  default: null,
  ...extra,
});

const form = [
  field("url", "text", { required: true }),
  field("token", "password"),
  field("timeout", "number"),
  field("exclude", "list"),
  field("web_app", "boolean", { default: false }),
];

test("a saved source fills the edit form, and saving gives the same settings back", () => {
  const saved = { url: "http://192.0.2.5:9925", timeout: 10, exclude: ["a", "b"], web_app: true }; // privacy:allow
  const values = valuesFrom(form, saved);
  assert.deepEqual(values, {
    url: "http://192.0.2.5:9925", // privacy:allow
    token: "",
    timeout: "10",
    exclude: "a, b",
    web_app: true,
  });
  assert.deepEqual(settingsFrom(form, values), saved);
});
