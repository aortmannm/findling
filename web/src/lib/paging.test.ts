import assert from "node:assert/strict";
import { test } from "node:test";
import type { Hit, SearchResult } from "./api.ts";
import {
  append,
  countLabel,
  listEnd,
  shouldLoadMore,
  tallyOf,
  updateTally,
  view,
} from "./paging.ts";

const hit = (source: string, id: string): Hit => ({
  source,
  id,
  kind: "note",
  type_label: "Note",
  file_type: null,
  doc_type: null,
  title: id,
  snippet: "",
  url: `https://example.com/${id}`,
  updated: "2026-01-01T00:00:00Z",
  date: null,
  score: null,
});

const page = (hits: Hit[], over: Partial<SearchResult> = {}): SearchResult => ({
  query: "q",
  took_ms: 1,
  hits,
  ...over,
});

const first = page([hit("mail", "1"), hit("mail", "2"), hit("notes", "3")], {
  has_more: true,
  totals: { mail: 250, notes: 1 },
  total: 251,
  total_is_lower_bound: false,
});

test("chips count every match the server counted, not just the hits of the page", () => {
  const tally = tallyOf(first);
  assert.equal(tally.bySource.get("mail"), 250);
  assert.equal(tally.total, 251);
});

test("without server totals (offline copy), chips count the hits", () => {
  const tally = tallyOf(page([hit("mail", "1"), hit("mail", "2")]));
  assert.equal(tally.bySource.get("mail"), 2);
  assert.equal(tally.counted, false);
});

test("a lower bound shows as N+", () => {
  assert.equal(countLabel(20, true), "20+");
  assert.equal(countLabel(0, true), "0");
  assert.equal(countLabel(20, false), "20");
});

test("a source with more matches than shown can load more; one fully shown cannot", () => {
  const tally = tallyOf(first);
  const none = new Map();
  assert.deepEqual(view(first, none, tally, "mail").hasMore, true);
  assert.deepEqual(view(first, none, tally, "notes").hasMore, false);
  assert.equal(view(first, none, tally, "mail").next, 2);
});

test("offline results never offer more", () => {
  const offline = page([hit("mail", "1")]);
  assert.equal(view(offline, new Map(), tallyOf(offline), "mail").hasMore, false);
  assert.equal(view(offline, new Map(), tallyOf(offline), null).hasMore, false);
});

test("a further page is appended once, and the offset moves on even past repeats", () => {
  const list = view(first, new Map(), tallyOf(first), null);
  const next = append(list, page([hit("notes", "3"), hit("mail", "4")], { has_more: false }));
  assert.deepEqual(
    next.hits.map((h) => h.id),
    ["1", "2", "3", "4"],
  );
  assert.equal(next.next, 5);
  assert.equal(next.hasMore, false);
});

test("a source shows its hits from every page loaded for all sources", () => {
  const all = append(view(first, new Map(), tallyOf(first), null), page([hit("mail", "4")]));
  const mail = view(first, new Map([["", all]]), tallyOf(first), "mail");
  assert.deepEqual(
    mail.hits.map((h) => h.id),
    ["1", "2", "4"],
  );
  assert.equal(mail.next, 3);
});

test("a page of one source only updates that source's count", () => {
  const tally = { ...tallyOf(first), lowerBound: true };
  const later = updateTally(tally, page([], { totals: { notes: 2 } }), "notes");
  assert.equal(later.bySource.get("notes"), 2);
  assert.equal(later.bySource.get("mail"), 250);
  assert.equal(later.total, 252);
  assert.equal(later.lowerBound, true);
});

test("a later page of all sources replaces the counts", () => {
  const tally = { ...tallyOf(first), lowerBound: true };
  const later = updateTally(tally, page([], { totals: { mail: 250, notes: 2 } }), null);
  assert.equal(later.total, 252);
  assert.equal(later.lowerBound, false);
});

test("scrolling near the end loads the next page by itself, once at a time", () => {
  const end = { nearView: true, hasMore: true, busy: false, failed: false };
  assert.equal(shouldLoadMore(end), true);
  assert.equal(shouldLoadMore({ ...end, busy: true }), false, "one request at a time");
  assert.equal(shouldLoadMore({ ...end, hasMore: false }), false, "stops at the end");
  assert.equal(shouldLoadMore({ ...end, nearView: false }), false);
});

test("after a failed page, only the button tries again", () => {
  const end = { nearView: true, hasMore: true, busy: false, failed: true };
  assert.equal(shouldLoadMore(end), false);
});

test("an empty page ends the list even if it claims more", () => {
  const list = view(first, new Map(), tallyOf(first), null);
  const next = append(list, page([], { has_more: true }));
  assert.equal(next.hasMore, false);
  assert.equal(
    shouldLoadMore({ nearView: true, hasMore: next.hasMore, busy: false, failed: false }),
    false,
  );
});

test("a page of repeats still moves the offset on", () => {
  const list = view(first, new Map(), tallyOf(first), null);
  const next = append(list, page([hit("mail", "1"), hit("mail", "2")], { has_more: true }));
  assert.equal(next.hits.length, 3);
  assert.equal(next.next, 5, "the next request asks for the next offset, not the same one");
});

test("the list end says whether more is loading, failed or all is shown", () => {
  const at = { hits: 3, hasMore: true, searching: false, failed: false };
  assert.equal(listEnd(at), "loading", "more is there: it loads as the end nears");
  assert.equal(listEnd({ ...at, failed: true }), "error");
  assert.equal(listEnd({ ...at, hasMore: false }), "end");
  assert.equal(listEnd({ ...at, hasMore: false, failed: true }), "end", "nothing left to retry");
  assert.equal(listEnd({ ...at, searching: true }), null, "a new search replaces the list");
  assert.equal(listEnd({ ...at, hits: 0, hasMore: false }), null, "no results says so above");
});
