/**
 * A hit's match score as shown next to it. The server sends `score` from 0 to 1
 * (1 = best) that never rises down the list; older servers send none.
 */

/** The score as a whole percentage (0–100), or null when there is none to show. */
export function matchPercent(score: unknown): number | null {
  if (typeof score !== "number" || !Number.isFinite(score)) return null;
  return Math.round(Math.min(1, Math.max(0, score)) * 100);
}

/**
 * Whether a result list has scores worth showing: only for a typed query (a time
 * range listed newest first is not ranked, so every hit would read 100%).
 */
export function scoresApply(query: string | undefined): boolean {
  return Boolean(query?.trim());
}
