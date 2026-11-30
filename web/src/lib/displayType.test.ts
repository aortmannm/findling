// The same cases as the server's table (tests/unit/test_display.py). Run: npm test
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { displayType } from "./displayType.ts";

interface Case {
  why: string;
  kind: string;
  title: string;
  extra: Record<string, unknown>;
  label: string;
  file_type: string | null;
  doc_type: string | null;
}

const cases = JSON.parse(
  readFileSync(new URL("../../../tests/display_types.json", import.meta.url), "utf8"),
) as Case[];

for (const c of cases) {
  test(c.why, () => {
    const shown = displayType(c.kind, c.title, c.extra);
    assert.deepEqual(
      [shown.label, shown.fileType, shown.docType],
      [c.label, c.file_type, c.doc_type],
    );
  });
}
