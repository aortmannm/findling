/**
 * Cache Storage names. The app shell gets a new cache per version; the ONNX runtime
 * (tens of MB) sits in a stable one, and transformers.js keeps the offline model in
 * its own cache. An update must only drop old shells, or offline search by meaning
 * would need a 240 MB download again after every update.
 */

export const SHELL_PREFIX = "seekloft-";
/** Named before the rename (Findling); kept so phones needn't download the runtime again. */
export const RUNTIME_CACHE = "findling-runtime";
/** Caches from before the renames (Findling, Recallo); nothing else reads them any more. */
const LEGACY_PREFIXES = ["findling-", "recallo-"];

export function shellCache(version: string): string {
  return `${SHELL_PREFIX}${version}`;
}

/** The caches to delete once the shell cache `current` is in place. */
export function staleCaches(keys: readonly string[], current: string): string[] {
  return keys.filter(
    (k) =>
      k !== current &&
      k !== RUNTIME_CACHE &&
      [SHELL_PREFIX, ...LEGACY_PREFIXES].some((prefix) => k.startsWith(prefix)),
  );
}

/**
 * The network's answer, unless it takes longer than `waitMs` and a cached copy
 * exists: then the copy. Without a copy it waits for the network; when the network
 * fails, the copy (or the failure, if there is none).
 */
export async function networkOrCached<T>(
  fresh: Promise<T>,
  cached: () => Promise<T | undefined>,
  waitMs: number,
): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  const late = new Promise<T | undefined>((resolve) => {
    timer = setTimeout(() => void cached().then(resolve, () => resolve(undefined)), waitMs);
  });
  try {
    return (await Promise.race([fresh, late])) ?? (await fresh);
  } catch (error) {
    const copy = await cached();
    if (copy === undefined) throw error;
    return copy;
  } finally {
    clearTimeout(timer);
  }
}
