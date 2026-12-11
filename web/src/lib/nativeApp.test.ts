import assert from "node:assert/strict";
import { test } from "node:test";
import { openFile, tellTheme } from "./nativeApp.ts";

test("in the Android app, the page tells the app its theme, for the status bar", () => {
  const sent: string[] = [];
  const bridge = { postMessage: (message: string) => sent.push(message) };
  tellTheme(true, bridge);
  tellTheme(false, bridge);
  assert.deepEqual(
    sent.map((m) => JSON.parse(m)),
    [
      { kind: "theme", dark: true },
      { kind: "theme", dark: false },
    ],
  );
  assert.doesNotThrow(() => tellTheme(true, null));
});

test("in the Android app, a file goes to the app, which opens it in the phone's viewer", async () => {
  const sent: string[] = [];
  const bridge = { postMessage: (message: string) => sent.push(message) };
  const bytes = new Uint8Array(70_000).map((_, i) => i % 251);
  const blob = new Blob([bytes], { type: "application/pdf" });

  await openFile(blob, "Rechnung 1.234.pdf", bridge);

  assert.equal(sent.length, 1);
  const message = JSON.parse(sent[0] as string);
  assert.equal(message.kind, "open-file");
  assert.equal(message.name, "Rechnung 1.234.pdf");
  assert.equal(message.type, "application/pdf");
  assert.deepEqual(new Uint8Array(Buffer.from(message.data, "base64")), bytes);
});
