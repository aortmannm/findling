/**
 * Query embeddings in the browser, with the same small model the server used for
 * the offline vectors. The model files come from Findling itself (no third-party
 * host) and are cached by the browser after the first download.
 */

type Extractor = (
  text: string,
  options: { pooling: "mean"; normalize: boolean },
) => Promise<{ data: Float32Array }>;

const PREFERENCE = "findling.semantic-offline";

let extractor: Promise<Extractor> | undefined;

/** Whether the user asked for the model on this device (kept across visits). */
export function requested(): boolean {
  try {
    return localStorage.getItem(PREFERENCE) === "1";
  } catch {
    return false;
  }
}

export function request(): void {
  try {
    localStorage.setItem(PREFERENCE, "1");
  } catch {
    // no storage: the request lasts for this page only
  }
}

async function loadFromServer(): Promise<Extractor> {
  const { env, pipeline } = await import("@huggingface/transformers");
  env.allowLocalModels = false;
  env.remoteHost = `${location.origin}/api/v1/offline/`;
  env.remotePathTemplate = "model/";
  const wasm = env.backends.onnx.wasm;
  if (wasm) wasm.wasmPaths = `${location.origin}/ort/`;
  const run = await pipeline("feature-extraction", "findling-offline", { dtype: "fp32" });
  return run as unknown as Extractor;
}

/** Load the model (downloads it the first time). A failed load is forgotten, so the
 * next call tries again. */
export function model(load: () => Promise<Extractor> = loadFromServer): Promise<Extractor> {
  const loading = extractor ?? load();
  extractor = loading;
  loading.catch(() => {
    if (extractor === loading) extractor = undefined;
  });
  return loading;
}

export async function embed(text: string): Promise<Float32Array> {
  const run = await model();
  const output = await run(text, { pooling: "mean", normalize: true });
  return output.data;
}
