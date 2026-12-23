/** Client for the Findling API (/api/v1). Types mirror the OpenAPI schema. */

import { apiFetch } from "./http.ts";
import type { AppLink } from "./openLink.ts";

export interface Hit {
  source: string;
  id: string;
  /** The connector's own kind; show `type_label` instead. */
  kind: string;
  /** "PDF", "Spreadsheet", "Recipe", ... */
  type_label: string;
  file_type: string | null;
  /** The owner's category, e.g. "Invoice". */
  doc_type: string | null;
  title: string;
  /** Text around the match. Only <mark> tags are markup; see `highlight`. */
  snippet: string;
  /** Opens the item; null when its source has no link for it (an IMAP server
   * without a webmail link), so the hit is shown without one. */
  url: string | null;
  updated: string;
  date: string | null; // when the thing happened, else `updated`; null if unknown
  score: number | null;
  /** The item in its service's own app, if it has one (older servers omit it). */
  app?: AppLink | null;
}

export interface SearchResult {
  query: string;
  took_ms: number;
  hits: Hit[];
  /** Another page follows (absent offline and from older servers). */
  has_more?: boolean;
  /** Matching items per source over all pages; absent if not counted. */
  totals?: Record<string, number> | null;
  total?: number | null;
  /** The totals are "at least": more hits found by meaning may follow. */
  total_is_lower_bound?: boolean;
  /** Limited to a workspace: its own texts that contain the query. */
  workspace_matches?: { part: "job_ad" | "notes"; snippet: string }[];
}

/** The server answered, but not with results. */
export class ServerError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(`search failed: ${status}`);
    this.name = "ServerError";
    this.status = status;
  }
}

/** A time range as the API takes it: ISO times with their UTC offset. */
export interface DateFilter {
  from?: string;
  to?: string;
  /** With a range: also include items that have no date. */
  undated?: boolean;
}

export async function search(
  query: string,
  options: {
    sources?: string[];
    offset?: number;
    limit?: number;
    dates?: DateFilter;
    /** Only this workspace's items. */
    workspace?: string | null;
    signal?: AbortSignal;
  } = {},
): Promise<SearchResult> {
  const params = new URLSearchParams({ q: query });
  for (const source of options.sources ?? []) params.append("source", source);
  if (options.offset) params.set("offset", String(options.offset));
  if (options.limit) params.set("limit", String(options.limit));
  if (options.workspace) params.set("workspace", options.workspace);
  const { from, to, undated } = options.dates ?? {};
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  if ((from || to) && undated) params.set("undated", "true");
  const response = await apiFetch(`/api/v1/search?${params}`, { signal: options.signal });
  if (!response.ok) throw new ServerError(response.status);
  return (await response.json()) as SearchResult;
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
