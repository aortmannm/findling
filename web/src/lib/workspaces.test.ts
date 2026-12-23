import assert from "node:assert/strict";
import { test } from "node:test";
import { byRole, guessRole, searchHref, type WorkspaceItem } from "./workspaces.ts";

function item(id: string, role: WorkspaceItem["role"]): WorkspaceItem {
  return { source: "files", id, role, title: id, added_at: 0 };
}

test("a hit's role is guessed from its kind, then its title", () => {
  assert.equal(guessRole({ kind: "email", title: "Your CV" }), "email");
  assert.equal(guessRole({ kind: "file", title: "CV_2026_v3.pdf" }), "cv");
  assert.equal(guessRole({ kind: "document", title: "Lebenslauf Bäckerei" }), "cv");
  assert.equal(guessRole({ kind: "file", title: "CVS checkout.txt" }), "other");
});

test("items are grouped in the order of an application, empty groups left out", () => {
  const groups = byRole([item("a", "email"), item("b", "cv"), item("c", "email")]);
  assert.deepEqual(
    groups.map((g) => [g.label, g.items.map((i) => i.id)]),
    [
      ["CV", ["b"]],
      ["Email", ["a", "c"]],
    ],
  );
});

test("a saved search opens as a search, whatever was stored", () => {
  assert.equal(searchHref("q=acme&range=30d&workspace=w1"), "/?q=acme&range=30d&workspace=w1");
  assert.equal(searchHref("//evil.example/?q=x&next=javascript:alert(1)"), "/?");
});
