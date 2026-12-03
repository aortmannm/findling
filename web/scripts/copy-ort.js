// Serve onnxruntime-web's WebAssembly runtime from Findling itself instead of a CDN,
// so offline semantic search works without any third-party host.
import { copyFileSync, mkdirSync, readdirSync } from "node:fs";

const from = "node_modules/onnxruntime-web/dist";
const to = "static/ort";
mkdirSync(to, { recursive: true });
for (const name of readdirSync(from)) {
  if (/^ort-wasm-simd-threaded(\.asyncify)?\.(mjs|wasm)$/.test(name)) {
    copyFileSync(`${from}/${name}`, `${to}/${name}`);
  }
}
