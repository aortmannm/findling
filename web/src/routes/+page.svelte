<script lang="ts">
import { onMount } from "svelte";
import { apiFetch, me } from "#lib/http.ts";
import { type Cited, ask, parts } from "#lib/ask.ts";
import * as embedder from "#lib/embed.ts";
import * as offline from "#lib/offline.ts";
import { groupBySource, type Hit, highlight, type SearchResult, search } from "#lib/api.ts";

const DEBOUNCE_MS = 120;

let query = $state("");
let result = $state<SearchResult | null>(null);
let error = $state("");
let only = $state<string | null>(null);
let usingOffline = $state(false);
let stored = $state(0);
let synced = $state<string | undefined>(undefined);
let semantic = $state(false);
let modelState = $state<"off" | "loading" | "ready" | "failed">("off");
// Service workers and the browser's model cache exist only on HTTPS or localhost.
const secure = typeof window !== "undefined" && window.isSecureContext;

const SYNC_EVERY_MS = 10 * 60 * 1000;
const PINNABLE = "recallo.pinnable";

let kept = $state<offline.Pin[]>([]);
let pinnable = $state<string[]>(readPinnable());
let pinning = $state<string | null>(null);

function readPinnable(): string[] {
  try {
    return JSON.parse(localStorage.getItem(PINNABLE) ?? "[]") as string[];
  } catch {
    return [];
  }
}

let canAsk = $state(false);
let isAdmin = $state(false);
let answer = $state<{ text: string; sources: Cited[]; busy: boolean } | null>(null);
let asking: AbortController | undefined;

async function askQuestion(): Promise<void> {
  asking?.abort();
  asking = new AbortController();
  answer = { text: "", sources: [], busy: true };
  try {
    await ask(
      query,
      (sources, text) => {
        answer = { text, sources, busy: true };
      },
      asking.signal,
    );
  } catch (e) {
    if (!(e instanceof DOMException && e.name === "AbortError")) {
      answer = { text: "The answer model is not available right now.", sources: [], busy: false };
      return;
    }
  }
  if (answer) answer = { ...answer, busy: false };
}

async function learnPinnable(): Promise<void> {
  try {
    const response = await apiFetch("/api/v1/status");
    if (!response.ok) return;
    const status = (await response.json()) as {
      ask: boolean;
      sources: { name: string; has_originals: boolean }[];
    };
    canAsk = status.ask;
    pinnable = status.sources.filter((s) => s.has_originals).map((s) => s.name);
    localStorage.setItem(PINNABLE, JSON.stringify(pinnable));
  } catch {
    // offline: keep what we knew
  }
}

async function keep(hit: Hit): Promise<void> {
  pinning = `${hit.source}:${hit.id}`;
  try {
    await offline.pin(hit.source, hit.id, hit.title);
    kept = await offline.pins();
  } catch {
    error = "Could not download the original.";
  }
  pinning = null;
}

async function drop(key: string): Promise<void> {
  await offline.unpin(key);
  kept = await offline.pins();
}

function openKept(pin: offline.Pin): void {
  window.open(URL.createObjectURL(pin.blob), "_blank", "noopener");
}

const keptKeys = $derived(new Set(kept.map((p) => p.key)));

async function refreshOffline(): Promise<void> {
  try {
    stored = await offline.sync();
    synced = await offline.lastSynced();
  } catch {
    // offline or the copy is disabled: keep what is stored
  }
}

async function loadModel(): Promise<void> {
  modelState = "loading";
  try {
    await embedder.model();
    modelState = "ready";
  } catch {
    modelState = "failed";
  }
}

function toggleSemantic(event: Event): void {
  semantic = (event.currentTarget as HTMLInputElement).checked;
  embedder.setWanted(semantic);
  if (semantic) void loadModel();
}

onMount(() => {
  void (async () => {
    void me().then((m) => {
      isAdmin = m?.role === "admin";
      if (m?.must_enroll) location.assign("/account/");
    });
    stored = await offline.load();
    kept = await offline.pins();
    void learnPinnable();
    synced = await offline.lastSynced();
    semantic = embedder.wanted();
    if (semantic && secure) void loadModel();
    await refreshOffline();
  })();
  const timer = setInterval(() => void refreshOffline(), SYNC_EVERY_MS);
  return () => clearInterval(timer);
});

async function searchOffline(text: string): Promise<SearchResult> {
  const started = performance.now();
  const vector = modelState === "ready" ? await embedder.embed(text) : undefined;
  const hits = offline.search(text, vector);
  return { query: text, took_ms: performance.now() - started, hits };
}

let timer: ReturnType<typeof setTimeout> | undefined;
let inflight: AbortController | undefined;

const hits = $derived(result?.hits.filter((h) => only === null || h.source === only) ?? []);
const groups = $derived(groupBySource(hits));
const sources = $derived([...new Set(result?.hits.map((h) => h.source) ?? [])]);

function run(text: string): void {
  asking?.abort();
  answer = null;
  clearTimeout(timer);
  inflight?.abort();
  if (!text.trim()) {
    result = null;
    error = "";
    return;
  }
  timer = setTimeout(async () => {
    inflight = new AbortController();
    try {
      result = await search(text, { signal: inflight.signal });
      usingOffline = false;
      error = "";
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;
      if (stored > 0) {
        result = await searchOffline(text);
        usingOffline = true;
        error = "";
      } else {
        error = "Search is not available right now.";
      }
    }
  }, DEBOUNCE_MS);
}

function openFirst(event: KeyboardEvent): void {
  const first = hits[0];
  if (event.key === "Enter" && first) window.open(first.url, "_blank", "noopener");
}

function when(hit: Hit): string {
  return new Date(hit.updated).toLocaleDateString();
}
</script>

<main>
  <header>
    <h1>Recallo</h1>
    <nav class="top">
      {#if isAdmin}<a class="setup" href="/setup/">Setup</a>{/if}
      <a class="setup" href="/account/">Account</a>
    </nav>
  </header>
  <input
    type="search"
    placeholder="Search everything, in any language"
    aria-label="Search"
    autocomplete="off"
    bind:value={query}
    oninput={() => run(query)}
    onkeydown={openFirst}
  />

  {#if canAsk && !usingOffline && query.trim()}
    <button class="ask" onclick={askQuestion} disabled={answer?.busy}>
      {answer?.busy ? "Thinking…" : "Ask"}
    </button>
  {/if}

  {#if answer}
    <section class="answer" aria-live="polite">
      <p>
        {#each parts(answer.text, answer.sources) as part, i (i)}
          {#if "text" in part}{part.text}{:else if part.cite}<a
              href={part.cite.url}
              target="_blank"
              rel="noopener"
              title={part.cite.title}>[{part.number}]</a
            >{:else}[{part.number}]{/if}
        {/each}
        {#if answer.busy}<span class="cursor">▍</span>{/if}
      </p>
      {#if answer.sources.length > 0 && !answer.busy}
        <ol>
          {#each answer.sources as cite (cite.number)}
            <li value={cite.number}>
              <a href={cite.url} target="_blank" rel="noopener">{cite.title}</a>
              <span class="meta">{cite.source}</span>
            </li>
          {/each}
        </ol>
      {/if}
    </section>
  {/if}

  {#if sources.length > 1}
    <nav aria-label="Filter by source">
      <button class:active={only === null} onclick={() => (only = null)}>All</button>
      {#each sources as source (source)}
        <button class:active={only === source} onclick={() => (only = source)}>{source}</button>
      {/each}
    </nav>
  {/if}

  {#if error}
    <p class="note">{error}</p>
  {:else if result && hits.length === 0}
    <p class="note">Nothing found for “{result.query}”.</p>
  {:else if result}
    <p class="note">
      {#if usingOffline}<span class="badge">offline</span>{/if}
      {result.hits.length} results in {Math.round(result.took_ms)} ms
    </p>
  {/if}

  {#each groups as [source, items] (source)}
    <section>
      <h2>{source}</h2>
      <ul>
        {#each items as hit (hit.id)}
          <li>
            <a href={hit.url} target="_blank" rel="noopener">{hit.title}</a>
            <span class="meta">{hit.kind} · {when(hit)}</span>
            {#if keptKeys.has(`${hit.source}:${hit.id}`)}
              <button class="keep" onclick={() => openKept(kept.find((p) => p.key === `${hit.source}:${hit.id}`)!)}>
                open offline copy
              </button>
            {:else if !usingOffline && pinnable.includes(hit.source)}
              <button class="keep" disabled={pinning !== null} onclick={() => keep(hit)}>
                {pinning === `${hit.source}:${hit.id}` ? "saving…" : "keep offline"}
              </button>
            {/if}
            <!-- highlight() escapes everything except <mark> -->
            <p>{@html highlight(hit.snippet)}</p>
          </li>
        {/each}
      </ul>
    </section>
  {/each}

  <footer>
    {#if kept.length > 0}
      <details>
        <summary>Kept offline ({kept.length})</summary>
        <ul class="kept">
          {#each kept as pin (pin.key)}
            <li>
              <button class="keep" onclick={() => openKept(pin)}>{pin.title}</button>
              <span class="meta">{pin.filename}</span>
              <button class="keep" onclick={() => drop(pin.key)}>remove</button>
            </li>
          {/each}
        </ul>
      </details>
    {/if}
    {#if !secure}
      <p>Offline use needs HTTPS. It turns on once Recallo is behind HTTPS.</p>
    {:else}
      <p>
        {#if stored > 0}
          Offline copy on this device: {stored} items{synced
            ? `, updated ${new Date(synced).toLocaleString()}`
            : ""}.
        {:else}
          Nothing to keep offline yet: connect a service first.
        {/if}
      </p>
      {#if stored > 0}
        <label class="option">
          <input type="checkbox" checked={semantic} onchange={toggleSemantic} />
          <span>
            Also search by meaning when offline (downloads a 240 MB model once)
            <span class="state">
              {modelState === "loading"
                ? "Downloading the model…"
                : modelState === "ready"
                  ? "Ready."
                  : modelState === "failed"
                    ? "The model could not be loaded."
                    : ""}
            </span>
          </span>
        </label>
      {/if}
    {/if}
  </footer>
</main>

<style>
  :global(body) {
    margin: 0;
    font-family: system-ui, sans-serif;
    background: Canvas;
    color: CanvasText;
  }
  main {
    max-width: 44rem;
    margin: 0 auto;
    padding: 1.5rem 1rem 4rem;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: baseline;
  }
  h1 {
    font-size: 1.25rem;
    margin: 0 0 1rem;
  }
  nav.top {
    display: flex;
    gap: 0.8rem;
  }
  a.setup {
    font-size: 0.85rem;
    font-weight: 400;
    opacity: 0.8;
  }
  input[type="search"] {
    width: 100%;
    box-sizing: border-box;
    font-size: 1.15rem;
    padding: 0.7rem 0.9rem;
    border: 1px solid color-mix(in srgb, CanvasText 30%, transparent);
    border-radius: 0.6rem;
    background: Field;
    color: FieldText;
  }
  nav {
    display: flex;
    flex-wrap: wrap;
    gap: 0.4rem;
    margin-top: 0.8rem;
  }
  nav button {
    font: inherit;
    font-size: 0.85rem;
    padding: 0.2rem 0.7rem;
    border-radius: 1rem;
    border: 1px solid color-mix(in srgb, CanvasText 25%, transparent);
    background: transparent;
    color: inherit;
    cursor: pointer;
  }
  nav button.active {
    background: #4f46e5;
    border-color: #4f46e5;
    color: white;
  }
  .note,
  .meta {
    font-size: 0.85rem;
    opacity: 0.7;
  }
  h2 {
    font-size: 0.8rem;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    opacity: 0.7;
    margin: 1.5rem 0 0.4rem;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    padding: 0.6rem 0;
    border-bottom: 1px solid color-mix(in srgb, CanvasText 12%, transparent);
  }
  a {
    font-weight: 600;
    color: #4f46e5;
    text-decoration: none;
    margin-right: 0.5rem;
  }
  @media (prefers-color-scheme: dark) {
    a {
      color: #a5b4fc;
    }
  }
  li p {
    margin: 0.25rem 0 0;
    font-size: 0.92rem;
    line-height: 1.4;
  }
  button.ask {
    margin-top: 0.7rem;
    font: inherit;
    padding: 0.4rem 1rem;
    border-radius: 0.5rem;
    border: none;
    background: #4f46e5;
    color: white;
    cursor: pointer;
  }
  .answer {
    margin-top: 1rem;
    padding: 0.9rem 1rem;
    border-radius: 0.6rem;
    background: color-mix(in srgb, #4f46e5 8%, transparent);
    white-space: pre-wrap;
  }
  .answer p {
    margin: 0;
    line-height: 1.5;
  }
  .answer ol {
    margin: 0.7rem 0 0;
    padding-left: 1.4rem;
    font-size: 0.85rem;
    white-space: normal;
  }
  .answer li {
    border: none;
    padding: 0.1rem 0;
  }
  .cursor {
    opacity: 0.6;
  }
  button.keep {
    font: inherit;
    font-size: 0.78rem;
    background: none;
    border: none;
    padding: 0;
    color: #4f46e5;
    cursor: pointer;
    text-decoration: underline;
  }
  ul.kept li {
    border: none;
    padding: 0.2rem 0;
    display: flex;
    gap: 0.6rem;
  }
  .badge {
    background: #b45309;
    color: white;
    border-radius: 0.3rem;
    padding: 0 0.35rem;
    margin-right: 0.3rem;
  }
  footer {
    margin-top: 3rem;
    font-size: 0.8rem;
    opacity: 0.75;
    display: grid;
    gap: 0.4rem;
  }
  footer p {
    margin: 0;
  }
  footer label.option {
    display: flex;
    gap: 0.5rem;
    align-items: flex-start;
  }
  footer label.option input {
    margin: 0.15rem 0 0;
  }
  footer .state {
    display: block;
    min-height: 1.2em; /* the line is always there, so nothing jumps when it fills */
  }
  li p :global(mark) {
    background: color-mix(in srgb, #facc15 45%, transparent);
    color: inherit;
    border-radius: 0.15rem;
  }
</style>
