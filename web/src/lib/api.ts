/** Client for the Recallo API (/api/v1). Types mirror the OpenAPI schema. */

import { apiFetch } from "./token.svelte.ts";

export interface Hit {
  source: string;
  id: string;
  kind: string;
  title: string;
  /** Text around the match. Only <mark> tags are markup; see `highlight`. */
  snippet: string;
  url: string;
  updated: string;
  score: number | null;
}

export interface SearchResult {
  query: string;
  took_ms: number;
  hits: Hit[];
}

export async function search(
  query: string,
  options: { sources?: string[]; signal?: AbortSignal } = {},
): Promise<SearchResult> {
  const params = new URLSearchParams({ q: query });
  for (const source of options.sources ?? []) params.append("source", source);
  const response = await apiFetch(`/api/v1/search?${params}`, { signal: options.signal });
  if (!response.ok) throw new Error(`search failed: ${response.status}`);
  return (await response.json()) as SearchResult;
}

/** Hits grouped by source, groups ordered by their best hit. */
export function groupBySource(hits: Hit[]): [string, Hit[]][] {
  const groups = new Map<string, Hit[]>();
  for (const hit of hits) {
    const group = groups.get(hit.source);
    if (group) group.push(hit);
    else groups.set(hit.source, [hit]);
  }
  return [...groups.entries()];
}

const ESCAPES: Record<string, string> = {
  "&": "&amp;",
  "<": "&lt;",
  ">": "&gt;",
  '"': "&quot;",
  "'": "&#39;",
};

/**
 * HTML for a snippet: everything escaped, then only the index's <mark> tags restored.
 * Snippets are text from indexed documents and must never inject markup.
 */
export function highlight(snippet: string): string {
  const escaped = snippet.replace(/[&<>"']/g, (c) => ESCAPES[c] ?? c);
  return escaped.replaceAll("&lt;mark&gt;", "<mark>").replaceAll("&lt;/mark&gt;", "</mark>");
}
