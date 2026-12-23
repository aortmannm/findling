import assert from "node:assert/strict";
import { test } from "node:test";
import { apiBounds, inRange, readState, resolve, writeState } from "./timeRange.ts";

const NOW = new Date(2026, 2, 15, 14, 30); // 15 Mar 2026, local time

test("relative presets end today and start at midnight", () => {
  const week = resolve({ preset: "7d" }, NOW);
  assert.deepEqual(week, { from: new Date(2026, 2, 9), to: null });
  assert.deepEqual(resolve({ preset: "this-year" }, NOW), { from: new Date(2026, 0, 1), to: null });
});

test("a year covers every second of it", () => {
  const year = resolve({ preset: "last-year" }, NOW);
  assert.deepEqual(year, { from: new Date(2025, 0, 1), to: new Date(2025, 11, 31, 23, 59, 59) });
  assert.deepEqual(resolve({ preset: "2023" }, NOW).from, new Date(2023, 0, 1));
});

test("custom days include the last day and may be open-ended", () => {
  const span = resolve({ from: "2026-03-01", to: "2026-03-31" }, NOW);
  assert.deepEqual(span.to, new Date(2026, 2, 31, 23, 59, 59));
  assert.deepEqual(resolve({ from: null, to: "2026-03-31" }, NOW).from, null);
});

test("the API gets the same instants, with the UTC offset", () => {
  const bounds = resolve({ from: "2026-03-01", to: "2026-03-31" }, NOW);
  const sent = apiBounds(bounds);
  assert.match(sent.from ?? "", /^2026-03-01T00:00:00[+-]\d{2}:\d{2}$/);
  assert.equal(new Date(sent.to ?? "").getTime(), bounds.to?.getTime());
  assert.deepEqual(apiBounds({ from: null, to: null }), {});
});

test("undated items pass only when asked, and only a range filters at all", () => {
  const bounds = resolve({ preset: "2025" }, NOW);
  assert.equal(inRange("2025-06-01T00:00:00Z", bounds, false), true);
  assert.equal(inRange("2026-06-01T00:00:00Z", bounds, false), false);
  assert.equal(inRange(null, bounds, false), false);
  assert.equal(inRange("1970-01-01T00:00:00Z", bounds, true), true);
  assert.equal(inRange(null, null, false), true);
});

test("the URL keeps presets relative and drops what is malformed", () => {
  const state = {
    q: "Miete",
    source: "paperless",
    range: { preset: "30d" },
    undated: true,
    workspace: "w1",
  };
  const params = writeState(state);
  assert.equal(params.toString(), "q=Miete&source=paperless&range=30d&undated=1&workspace=w1");
  assert.deepEqual(readState(params), state);
  const custom = readState(new URLSearchParams("from=2026-03-31&to=2026-03-01&range=soon"));
  assert.deepEqual(custom.range, { from: "2026-03-01", to: "2026-03-31" }, "swapped into order");
  const bad = readState(new URLSearchParams("from=March&undated=1"));
  assert.deepEqual(bad, { q: "", source: null, range: null, undated: false, workspace: null });
});
