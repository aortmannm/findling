/**
 * Cache Storage names. The app shell gets a new cache per version; the ONNX runtime
 * (tens of MB) sits in a stable one, and transformers.js keeps the offline model in
 * its own cache. An update must only drop old shells, or offline search by meaning
 * would need a 240 MB download again after every update.
 */

export const SHELL_PREFIX = "findling-";
export const RUNTIME_CACHE = "findling-runtime";
/** Caches from before the rename (Recallo); nothing reads them any more. */
const LEGACY_PREFIX = "recallo-";

export function shellCache(version: string): string {
  return `${SHELL_PREFIX}${version}`;
}

/** The caches to delete once the shell cache `current` is in place. */
export function staleCaches(keys: readonly string[], current: string): string[] {
  return keys.filter(
    (k) =>
      k.startsWith(LEGACY_PREFIX) ||
      (k.startsWith(SHELL_PREFIX) && k !== current && k !== RUNTIME_CACHE),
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
