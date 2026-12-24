import assert from "node:assert/strict";
import { test } from "node:test";
import { IndexBuilder, open, type Searchable, score } from "./textIndex.ts";

function index(...docs: [title: string, text: string, tags?: string[]][]): Searchable {
  const builder = new IndexBuilder();
  for (const [title, text, tags = []] of docs) builder.add(title, text, tags);
  return open(builder.finish());
}

/** The matching documents of a one-part index, best first. */
function ranked(part: Searchable, query: string, match: "all" | "any" = "all"): number[] {
  const scores = [...(score([part], query, match)[0] ?? [])];
  return scores
    .map((value, doc) => ({ value, doc }))
    .filter(({ value }) => value > 0)
    .sort((a, b) => b.value - a.value)
    .map(({ doc }) => doc);
}

test("matches whole words, beginnings and small typos, whole words first", () => {
  const part = index(["", "a garten"], ["", "the gardens"], ["", "a garden"], ["", "unrelated"]);
  assert.deepEqual(ranked(part, "Garten"), [0, 2]);
  assert.equal(ranked(part, "Garden")[0], 2);
  assert.deepEqual(ranked(part, "Garden").sort(), [0, 1, 2]);
  assert.deepEqual(ranked(part, "gard").sort(), [1, 2]);
});

test("short words allow no typos", () => {
  assert.deepEqual(ranked(index(["", "cat"], ["", "car"]), "cat"), [0]);
});

test("a title match counts more than one in the text; tags are searched", () => {
  const part = index(["other", "invoice"], ["invoice", "other"], ["other", "other", ["invoice"]]);
  assert.equal(ranked(part, "invoice")[0], 1);
  assert.equal(ranked(part, "invoice").length, 3);
});

test("all words must match, or any", () => {
  const part = index(["", "red apple"], ["", "red pear"], ["", "green plum"]);
  assert.deepEqual(ranked(part, "red apple"), [0]);
  assert.deepEqual(ranked(part, "red apple", "any"), [0, 1]);
});

test("umlauts and punctuation", () => {
  const part = index(["Straßenbahn-Übersicht", "Zürich, Köln"]);
  for (const query of ["übersicht", "KÖLN", "straßen"]) assert.deepEqual(ranked(part, query), [0]);
  assert.deepEqual(ranked(part, "..."), []);
});

test("splitting the documents over two parts doesn't change their scores", () => {
  const docs: [string, string][] = [
    ["Trip", "train to the lake"],
    ["Lake", "a long walk around the lake"],
    ["Recipe", "bread"],
  ];
  const whole = [...(score([index(...docs)], "lake", "all")[0] ?? [])];
  const split = score([index(...docs.slice(0, 1)), index(...docs.slice(1))], "lake", "all");
  split
    .flatMap((part) => [...part])
    .forEach((value, i) => {
      assert.ok(Math.abs(value - (whole[i] ?? 0)) < 1e-9);
    });
});

test("empty parts", () => {
  assert.deepEqual(ranked(index(), "word"), []);
});
