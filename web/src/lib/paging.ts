/**
 * "Load more" and the per-source counts of a search. Kept free of UI state so the
 * rules are easy to test.
 */

import type { Hit, SearchResult } from "./api.ts";

/** The hits shown for one filter (all sources, or one), and whether more follow. */
export interface Paged {
  hits: Hit[];
  hasMore: boolean;
  /** The offset of the next page in the server's list for this filter. */
  next: number;
}

/** How many items match, per source and in all. */
export interface Tally {
  bySource: Map<string, number>;
  total: number;
  /** More hits found only by meaning may follow: the counts are "at least". */
  lowerBound: boolean;
  /** The server counted every match, not just the hits it returned. */
  counted: boolean;
}

/** The counts of a first page: the server's totals, or (offline, older servers) its hits. */
export function tallyOf(result: SearchResult): Tally {
  if (result.totals) {
    const bySource = new Map(Object.entries(result.totals));
    const total = result.total ?? [...bySource.values()].reduce((a, b) => a + b, 0);
    return { bySource, total, lowerBound: result.total_is_lower_bound ?? false, counted: true };
  }
  const bySource = new Map<string, number>();
  for (const hit of result.hits) bySource.set(hit.source, (bySource.get(hit.source) ?? 0) + 1);
  return { bySource, total: result.hits.length, lowerBound: false, counted: false };
}

/**
 * The counts after a further page. A page of all sources brings totals for all of
 * them; a page of one source can only tell more about that one.
 */
export function updateTally(tally: Tally, page: SearchResult, source: string | null): Tally {
  if (!page.totals) return tally;
  if (source === null) return tallyOf(page);
  const bySource = new Map(tally.bySource);
  const before = bySource.get(source) ?? 0;
  const now = page.totals[source] ?? 0;
  bySource.set(source, Math.max(before, now));
  return { ...tally, bySource, total: tally.total + Math.max(0, now - before) };
}

/** "20", or "250+" when more may follow. */
export function countLabel(n: number, lowerBound: boolean): string {
  return lowerBound && n > 0 ? `${n}+` : String(n);
}

/**
 * What a filter shows: the hits loaded for it, or, before its first "load more",
 * the hits loaded for all sources cut down to that source.
 */
export function view(
  first: SearchResult,
  loaded: ReadonlyMap<string, Paged>,
  tally: Tally,
  source: string | null,
): Paged {
  const all = loaded.get("") ?? {
    hits: first.hits,
    hasMore: first.has_more ?? false,
    next: first.hits.length,
  };
  if (source === null) return all;
  const own = loaded.get(source);
  if (own) return own;
  const hits = all.hits.filter((h) => h.source === source);
  const next = hits.length;
  if (!tally.counted) return { hits, hasMore: false, next };
  const more = (tally.bySource.get(source) ?? 0) > hits.length;
  return { hits, hasMore: more || (tally.lowerBound && all.hasMore), next };
}

/**
 * `list` with the next page appended. Hits found only by meaning can move up the
 * ranking as the server looks further down the list, so a hit already shown is
 * not shown twice.
 */
export function append(list: Paged, page: SearchResult): Paged {
  const seen = new Set(list.hits.map(key));
  const fresh = page.hits.filter((h) => !seen.has(key(h)));
  return {
    hits: [...list.hits, ...fresh],
    // An empty page ends the list, whatever it says: asking again would loop.
    hasMore: (page.has_more ?? false) && page.hits.length > 0,
    next: list.next + page.hits.length,
  };
}

/** What the end of the list is doing right now. */
export interface ListEnd {
  /** The end of the list is (nearly) on screen. */
  nearView: boolean;
  hasMore: boolean;
  /** A search or a further page is on its way. */
  busy: boolean;
  /** The last page failed; only a click on "Load more" tries again. */
  failed: boolean;
}

/** Load the next page by itself: the reader scrolled near the end and more is there. */
export function shouldLoadMore(end: ListEnd): boolean {
  return end.nearView && end.hasMore && !end.busy && !end.failed;
}

function key(hit: Hit): string {
  return `${hit.source}:${hit.id}`;
}

/** What the footer under the result list shows. */
export type ListEndState = "loading" | "error" | "end";

/**
 * The footer under the result list: more is loading (it loads as soon as the end
 * nears the screen), the last page failed, or every result is shown. Nothing while
 * a new search runs or when there are no results (the status line says so).
 */
export function listEnd(list: {
  hits: number;
  hasMore: boolean;
  searching: boolean;
  failed: boolean;
}): ListEndState | null {
  if (list.searching || list.hits === 0) return null;
  if (!list.hasMore) return "end";
  return list.failed ? "error" : "loading";
}
