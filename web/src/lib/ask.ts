/** "Ask": a cited answer from the local LLM, streamed as it is written. */

import type { DateFilter } from "./api.ts";
import { apiFetch } from "./http.ts";
import { SERVER_TIMEOUT_MS } from "./searchFlow.ts";

export interface Cited {
  number: number;
  title: string;
  source: string;
  url: string | null;
}

export type Part = { text: string } | { cite: Cited | undefined; number: number };

/** What an answer may draw on: the search's workspace, source and time filters. */
export interface Scope {
  sources?: string[];
  dates?: DateFilter;
  workspace?: string | null;
}

/** Stream an answer; `onUpdate` gets the sources once and the text so far. */
export async function ask(
  question: string,
  onUpdate: (sources: Cited[], text: string) => void,
  signal?: AbortSignal,
  scope: Scope = {},
): Promise<void> {
  if (!navigator.onLine) throw new Error("ask needs the server");
  // The answer may take long to write, but the server must start answering soon.
  const started = new AbortController();
  const timer = setTimeout(() => started.abort(), SERVER_TIMEOUT_MS);
  let response: Response;
  try {
    response = await apiFetch("/api/v1/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question,
        sources: scope.sources ?? [],
        ...scope.dates,
        ...(scope.workspace ? { workspace: scope.workspace } : {}),
      }),
      signal: signal ? AbortSignal.any([signal, started.signal]) : started.signal,
    });
  } catch (error) {
    if (started.signal.aborted && !signal?.aborted) throw new Error("ask: no answer in time");
    throw error;
  } finally {
    clearTimeout(timer);
  }
  if (signal?.aborted) throw new DOMException("replaced", "AbortError");
  if (!response.ok || !response.body) throw new Error(`ask failed: ${response.status}`);
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let sources: Cited[] = [];
  let text = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    const lines = buffer.split("\n");
    buffer = lines.pop() ?? "";
    for (const line of lines.filter(Boolean)) {
      const event = JSON.parse(line) as { sources?: Cited[]; text?: string; error?: string };
      if (event.sources) sources = event.sources;
      if (event.text) text += event.text;
      if (event.error) text += `\n\n(${event.error})`;
      onUpdate(sources, text);
    }
  }
}

/** Split an answer into text and [n] citations, so citations can become links. */
export function parts(text: string, sources: Cited[]): Part[] {
  const out: Part[] = [];
  let last = 0;
  for (const match of text.matchAll(/\[(\d+)\]/g)) {
    const at = match.index ?? 0;
    if (at > last) out.push({ text: text.slice(last, at) });
    const number = Number(match[1]);
    out.push({ number, cite: sources.find((s) => s.number === number) });
    last = at + match[0].length;
  }
  if (last < text.length) out.push({ text: text.slice(last) });
  return out;
}
