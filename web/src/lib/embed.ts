/**
 * Query embeddings in the browser, with the same small model the server used for
 * the offline vectors. The model files come from Seekloft itself (no third-party
 * host) and are cached by the browser after the first download.
 */

type Extractor = (
  text: string,
  options: { pooling: "mean"; normalize: boolean },
) => Promise<{ data: Float32Array }>;

const PREFERENCE = "seekloft.semantic-offline";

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

export interface FileProgress {
  loaded: number;
  total: number;
}

/**
 * How much of the model is downloaded, 0 to 1, over all its files by bytes. 0 until the
 * size of the model itself is known: the small files before it would show 100 %.
 */
export function downloadShare(files: Map<string, FileProgress>): number {
  if (![...files.keys()].some((name) => name.endsWith(".onnx"))) return 0;
  let loaded = 0;
  let total = 0;
  for (const file of files.values()) {
    loaded += file.loaded;
    total += file.total;
  }
  return total > 0 ? Math.round((loaded / total) * 1000) / 1000 : 0;
}

let progressListener: ((share: number) => void) | undefined;

/** Called with the download share (0 to 1) while the model downloads. */
export function onProgress(listener: (share: number) => void): void {
  progressListener = listener;
}

async function loadFromServer(): Promise<Extractor> {
  const { env, pipeline } = await import("@huggingface/transformers");
  env.allowLocalModels = false;
  env.remoteHost = `${location.origin}/api/v1/offline/`;
  env.remotePathTemplate = "model/";
  const wasm = env.backends.onnx.wasm;
  if (wasm) wasm.wasmPaths = `${location.origin}/ort/`;
  const files = new Map<string, FileProgress>();
  // The name is part of the cached files' address: changing it downloads the model again.
  const run = await pipeline("feature-extraction", "seekloft-offline", {
    dtype: "fp32",
    progress_callback: (info) => {
      if (info.status !== "progress") return;
      files.set(info.file, { loaded: info.loaded, total: info.total });
      progressListener?.(downloadShare(files));
    },
  });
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
