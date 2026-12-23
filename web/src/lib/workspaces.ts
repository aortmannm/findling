/**
 * Workspaces: one per application, holding references to indexed items, the job ad,
 * company notes and saved searches. Kept free of UI state; the store is
 * workspaceStore.svelte.ts.
 */

import type { Hit } from "./api.ts";
import { apiFetch, postJson, problem } from "./http.ts";
import { readState, type SearchState, writeState } from "./timeRange.ts";

export type ItemRole = "job_ad" | "cv" | "email" | "notes" | "other";

/** In the order a workspace shows them. */
export const ROLES: { id: ItemRole; label: string }[] = [
  { id: "job_ad", label: "Job ad" },
  { id: "cv", label: "CV" },
  { id: "email", label: "Email" },
  { id: "notes", label: "Company notes" },
  { id: "other", label: "Other" },
];

export interface WorkspaceItem {
  source: string;
  id: string;
  role: ItemRole;
  /** As of when it was added. */
  title: string;
  added_at: number;
}

export interface SavedSearch {
  id: string;
  name: string;
  /** The search page's URL parameters. */
  params: string;
}

export interface Workspace {
  id: string;
  name: string;
  job_url: string;
  job_ad: string;
  notes: string;
  created_at: number;
  updated_at: number;
  items: WorkspaceItem[];
  searches: SavedSearch[];
}

export type WorkspaceTexts = Partial<Pick<Workspace, "name" | "job_url" | "job_ad" | "notes">>;

const BASE = "/api/v1/workspaces";

function at(id: string, rest = ""): string {
  return `${BASE}/${encodeURIComponent(id)}${rest}`;
}

async function answer<T>(request: Promise<Response>): Promise<T> {
  const response = await request;
  if (!response.ok) throw new Error(await problem(response));
  return (response.status === 204 ? undefined : await response.json()) as T;
}

export const api = {
  list: () => answer<Workspace[]>(apiFetch(BASE)),
  create: (name: string) => answer<Workspace>(postJson(BASE, { name })),
  update: (id: string, texts: WorkspaceTexts) => answer<Workspace>(postJson(at(id), texts, "PUT")),
  remove: (id: string) => answer<void>(apiFetch(at(id), { method: "DELETE" })),
  putItem: (id: string, item: { source: string; id: string }, role: ItemRole) =>
    answer<Workspace>(
      postJson(at(id, "/items"), { source: item.source, id: item.id, role }, "PUT"),
    ),
  removeItem: (id: string, item: { source: string; id: string }) =>
    answer<Workspace>(
      apiFetch(at(id, `/items?${new URLSearchParams({ source: item.source, id: item.id })}`), {
        method: "DELETE",
      }),
    ),
  saveSearch: (id: string, name: string, params: string) =>
    answer<Workspace>(postJson(at(id, "/searches"), { name, params })),
  removeSearch: (id: string, search: string) =>
    answer<Workspace>(
      apiFetch(at(id, `/searches/${encodeURIComponent(search)}`), { method: "DELETE" }),
    ),
};

/** The key of an item in the offline copy and in lists: "<source>:<id>". */
export function keyOf(item: { source: string; id: string }): string {
  return `${item.source}:${item.id}`;
}

export function holds(workspace: Workspace, item: { source: string; id: string }): boolean {
  return workspace.items.some((i) => i.source === item.source && i.id === item.id);
}

/** What a hit most likely is in an application; the user can choose otherwise. */
export function guessRole(hit: Pick<Hit, "kind" | "title">): ItemRole {
  if (/mail|message/i.test(hit.kind)) return "email";
  if (/\b(cv|resume|résumé|curriculum|lebenslauf)\b/i.test(hit.title.replaceAll("_", " ")))
    return "cv";
  return "other";
}

/** The items by role, without the empty ones. */
export function byRole(items: WorkspaceItem[]): { label: string; items: WorkspaceItem[] }[] {
  return ROLES.map(({ id, label }) => ({
    label,
    items: items.filter((i) => i.role === id),
  })).filter((group) => group.items.length > 0);
}

/**
 * The address that runs a saved search. Read and written again, so whatever is stored
 * can only ever become a search on this site.
 */
export function searchHref(params: string): string {
  return `/?${writeState(readState(new URLSearchParams(params)))}`;
}

/** A name to offer for a search about to be saved. */
export function searchName(state: SearchState): string {
  return state.q.trim() || "Saved search";
}

/** What to tell the user when a change failed. */
export function failure(error: unknown): string {
  if (error instanceof TypeError) return "The server can't be reached. Try again when connected.";
  return error instanceof Error ? error.message : String(error);
}
