<script lang="ts">
import TokenPrompt from "#lib/TokenPrompt.svelte";
import { groupBySource, type Hit, highlight, type SearchResult, search } from "#lib/api.ts";

const DEBOUNCE_MS = 120;

let query = $state("");
let result = $state<SearchResult | null>(null);
let error = $state("");
let only = $state<string | null>(null);

let timer: ReturnType<typeof setTimeout> | undefined;
let inflight: AbortController | undefined;

const hits = $derived(result?.hits.filter((h) => only === null || h.source === only) ?? []);
const groups = $derived(groupBySource(hits));
const sources = $derived([...new Set(result?.hits.map((h) => h.source) ?? [])]);

function run(text: string): void {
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
      error = "";
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "AbortError")) {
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
    <a class="setup" href="/setup/">Setup</a>
  </header>
  <TokenPrompt />
  <input
    type="search"
    placeholder="Search everything, in any language"
    aria-label="Search"
    autocomplete="off"
    bind:value={query}
    oninput={() => run(query)}
    onkeydown={openFirst}
  />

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
    <p class="note">{result.hits.length} results in {Math.round(result.took_ms)} ms</p>
  {/if}

  {#each groups as [source, items] (source)}
    <section>
      <h2>{source}</h2>
      <ul>
        {#each items as hit (hit.id)}
          <li>
            <a href={hit.url} target="_blank" rel="noopener">{hit.title}</a>
            <span class="meta">{hit.kind} · {when(hit)}</span>
            <!-- highlight() escapes everything except <mark> -->
            <p>{@html highlight(hit.snippet)}</p>
          </li>
        {/each}
      </ul>
    </section>
  {/each}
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
  a.setup {
    font-size: 0.85rem;
    font-weight: 400;
    opacity: 0.8;
  }
  input {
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
  li p :global(mark) {
    background: color-mix(in srgb, #facc15 45%, transparent);
    color: inherit;
    border-radius: 0.15rem;
  }
</style>
