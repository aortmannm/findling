<script lang="ts">
import { onMount, untrack } from "svelte";
import { goto } from "$app/navigation";
import {
  type DateFilter,
  type Hit,
  highlight,
  type SearchResult,
  search,
  ServerError,
} from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { type Cited, ask, parts } from "#lib/ask.ts";
import { connection } from "#lib/connection.svelte.ts";
import { displayType } from "#lib/displayType.ts";
import { formatDate } from "#lib/format.ts";
import { offlineCopy } from "#lib/offlineCopy.svelte.ts";
import { currentPlatform, hasLink, linkAttributes, openItem } from "#lib/openLink.ts";
import {
  append,
  countLabel,
  listEnd,
  type Paged,
  shouldLoadMore,
  tallyOf,
  updateTally,
  view,
} from "#lib/paging.ts";
import { SERVER_TIMEOUT_MS, type Sources, searchAnywhere } from "#lib/searchFlow.ts";
import AddToWorkspace from "#lib/AddToWorkspace.svelte";
import BackToTop from "#lib/BackToTop.svelte";
import ResultsFooter from "#lib/ResultsFooter.svelte";
import TimeRangeFilter from "#lib/TimeRangeFilter.svelte";
import WorkspaceBar from "#lib/WorkspaceBar.svelte";
import {
  apiBounds,
  type Bounds,
  readState,
  resolve,
  type TimeRange,
  writeState,
} from "#lib/timeRange.ts";
import Badge from "#lib/ui/Badge.svelte";
import Button from "#lib/ui/Button.svelte";
import Icon from "#lib/ui/Icon.svelte";
import IconButton from "#lib/ui/IconButton.svelte";
import Pill from "#lib/ui/Pill.svelte";
import Skeleton from "#lib/ui/Skeleton.svelte";
import {
  dragScroll,
  type Edges,
  revealInRow,
  scrollByPage,
  scrollFade,
} from "#lib/ui/scrollFade.ts";
import { sourceColor } from "#lib/ui/sourceColor.ts";
import { matchPercent, scoresApply } from "#lib/score.ts";
import { scorePreference } from "#lib/scorePreference.svelte.ts";
import { workspaceStore } from "#lib/workspaceStore.svelte.ts";
import { holds, keyOf } from "#lib/workspaces.ts";

const DEBOUNCE_MS = 120;
/** Faster answers keep the old results (dimmed); slower ones show placeholders. */
const SKELETON_AFTER_MS = 150;

let input = $state<HTMLInputElement>();
let filterRow = $state<HTMLElement>();
let query = $state("");
let result = $state<SearchResult | null>(null);
let error = $state("");
let only = $state<string | null>(null);
let range = $state<TimeRange | null>(null);
/** With a range: also show items that have no date. */
let undated = $state(false);
/** The workspace the search is limited to. */
let workspace = $state<string | null>(null);
/** "<source>:<id>" of the hit being added to a workspace, if any. */
let adding = $state<string | null>(null);
/** The time filter of the results shown, resolved when they were searched. */
let searched: { bounds: Bounds | null; dates: DateFilter } = { bounds: null, dates: {} };
let usingOffline = $state(false);
let loading = $state(false);
let slow = $state(false);
/** Pages loaded beyond the first, per filter ("" = all sources). */
let loaded = $state(new Map<string, Paged>());
let tally = $state(tallyOf({ query: "", took_ms: 0, hits: [] }));
let loadingMore = $state(false);
/** The last further page failed; the "Load more" button offers a retry. */
let moreFailed = $state(false);
/** The end of the list is within reach of the screen. */
let endNearView = $state(false);
let moreRequest: AbortController | undefined;

let answer = $state<{ text: string; sources: Cited[]; busy: boolean } | null>(null);
let asking: AbortController | undefined;

async function askQuestion(): Promise<void> {
  asking?.abort();
  asking = new AbortController();
  answer = { text: "", sources: [], busy: true };
  try {
    const { dates } = currentFilter();
    await ask(
      query,
      (sources, text) => {
        answer = { text, sources, busy: true };
      },
      asking.signal,
      { sources: only === null ? [] : [only], dates, workspace },
    );
  } catch (e) {
    if (!(e instanceof DOMException && e.name === "AbortError")) {
      answer = { text: "The answer model is not available right now.", sources: [], busy: false };
      return;
    }
  }
  if (answer) answer = { ...answer, busy: false };
}

async function keep(hit: Hit): Promise<void> {
  if (!(await offlineCopy.keep(hit))) error = "Could not download the original.";
}

let timer: ReturnType<typeof setTimeout> | undefined;
let slowTimer: ReturnType<typeof setTimeout> | undefined;
let inflight: AbortController | undefined;
const platform = currentPlatform();
/** The time filter as of now: relative ranges ("last 7 days") end today. */
function currentFilter(): { bounds: Bounds | null; dates: DateFilter } {
  if (range === null) return { bounds: null, dates: {} };
  const bounds = resolve(range, new Date());
  return { bounds, dates: { ...apiBounds(bounds), undated } };
}

const searchSources: Sources = {
  server: (text, signal) => search(text, { signal, dates: searched.dates, workspace }),
  local: async (text) =>
    offlineCopy.search(text, { bounds: searched.bounds, undated, keys: await workspaceKeys() }),
  hasLocal: () => offlineCopy.stored > 0,
  online: () => navigator.onLine,
  reachable: () => connection.maybeReachable,
  timeoutMs: SERVER_TIMEOUT_MS,
};

/** For an offline search: the workspace's items. An unknown workspace has none, so the
 * search never widens to everything. */
async function workspaceKeys(): Promise<Set<string> | undefined> {
  if (workspace === null) return undefined;
  await workspaceStore.start();
  return new Set(workspaceStore.get(workspace)?.items.map(keyOf));
}

const ownMatches = $derived(only === null ? (result?.workspace_matches ?? []) : []);
const shown = $derived(result ? view(result, loaded, tally, only) : null);
const hits = $derived(shown?.hits ?? []);
const showScores = $derived(scorePreference.show && scoresApply(result?.query));
/** Matches of the current filter, as far as known. */
const matching = $derived(only === null ? tally.total : (tally.bySource.get(only) ?? 0));
/** Known sources first, then any that only appear in results (e.g. offline). */
const sources = $derived([...new Set([...app.sources, ...tally.bySource.keys()])]);

/** Stop a further page on its way: a new search or another filter replaces it. */
function cancelMore(): void {
  moreRequest?.abort();
  moreRequest = undefined;
  loadingMore = false;
  moreFailed = false;
}

/** Fetch the next page of the current filter and append it. */
/** Each offset of a list is asked for once, so no answer can make it loop. */
let asked = new Set<string>();

async function loadMore(): Promise<void> {
  if (!result || !shown?.hasMore || loadingMore) return;
  const first = result;
  const source = only;
  const list = shown;
  const ask = `${source ?? ""}@${list.next}`;
  if (asked.has(ask) && !moreFailed) return;
  asked.add(ask);
  const request = new AbortController();
  moreRequest = request;
  loadingMore = true;
  moreFailed = false;
  try {
    const next = await search(first.query.trim(), {
      sources: source === null ? [] : [source],
      offset: list.next,
      dates: searched.dates,
      workspace,
      signal: request.signal,
    });
    if (request.signal.aborted) {
      asked.delete(ask); // replaced, not answered: may be asked again
      return;
    }
    loaded = new Map(loaded).set(source ?? "", append(list, next));
    tally = updateTally(tally, next, source);
  } catch {
    if (request.signal.aborted) asked.delete(ask);
    else moreFailed = true;
  } finally {
    if (moreRequest === request) {
      moreRequest = undefined;
      loadingMore = false;
    }
  }
}

// Infinite scroll: load the next page once the end of the list nears the screen,
// and again while it stays there (a short page doesn't fill the screen).
$effect(() => {
  const end = { nearView: endNearView, hasMore: shown?.hasMore ?? false, failed: moreFailed };
  if (shouldLoadMore({ ...end, busy: loadingMore || loading })) untrack(() => void loadMore());
});

// Another filter: a page still on its way for the old one is no longer wanted.
$effect(() => {
  void only;
  cancelMore();
});

/** Reports whether `node` is within 600px of the screen. */
function nearView(node: HTMLElement): { destroy: () => void } {
  const observer = new IntersectionObserver(
    ([entry]) => {
      endNearView = entry?.isIntersecting ?? false;
    },
    { rootMargin: "600px 0px" },
  );
  observer.observe(node);
  return {
    destroy: () => {
      observer.disconnect();
      endNearView = false;
    },
  };
}

function settle(): void {
  loading = false;
  slow = false;
  clearTimeout(slowTimer);
}

function run(text: string): void {
  asking?.abort();
  answer = null;
  clearTimeout(timer);
  inflight?.abort();
  cancelMore();
  if (!text.trim() && range === null && workspace === null) {
    result = null;
    error = "";
    settle();
    return;
  }
  timer = setTimeout(async () => {
    inflight = new AbortController();
    const signal = inflight.signal;
    loading = true;
    clearTimeout(slowTimer);
    slowTimer = setTimeout(() => {
      if (loading) slow = true;
    }, SKELETON_AFTER_MS);
    try {
      await offlineCopy.counted(); // the copy is known before deciding where to search
      searched = currentFilter();
      const answer = await searchAnywhere(text, searchSources, signal);
      result = answer.result;
      loaded = new Map();
      asked = new Set();
      tally = tallyOf(answer.result);
      usingOffline = answer.mode === "offline";
      error = "";
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") return;
      const gone = workspace !== null && e instanceof ServerError && e.status === 404;
      if (gone) result = null;
      error = gone ? "This workspace no longer exists." : "Search is not available right now.";
    } finally {
      if (!signal.aborted) settle();
    }
  }, DEBOUNCE_MS);
}

function clear(): void {
  query = "";
  run("");
  saveState(false);
  input?.focus();
}

// The search lives in the URL (q, source, range or from/to, undated, workspace), so the back
// button and bookmarks work. Typing replaces the entry; a new filter adds one.
let urlTimer: ReturnType<typeof setTimeout> | undefined;
const URL_DEBOUNCE_MS = 400;

/** What is searched for now, as the URL and a saved search hold it. */
const current = $derived({
  q: query.trim() ? query : "",
  source: only,
  range,
  undated,
  workspace,
});

function saveState(newEntry: boolean): void {
  clearTimeout(urlTimer);
  const params = writeState(current);
  const search = params.size > 0 ? `?${params}` : "";
  if (search === location.search) return;
  void goto(`${location.pathname}${search}`, { shallow: true, replace: !newEntry });
}

function typed(): void {
  run(query);
  clearTimeout(urlTimer);
  urlTimer = setTimeout(() => saveState(false), URL_DEBOUNCE_MS);
}

function chooseSource(source: string | null): void {
  only = source;
  saveState(true);
}

function chooseRange(next: TimeRange | null, showUndated: boolean): void {
  range = next;
  undated = next !== null && showUndated;
  saveState(true);
  run(query);
}

function chooseWorkspace(id: string | null): void {
  workspace = id;
  saveState(true);
  run(query);
}

/** Take the search from the URL: on opening the page, and on back and forward. */
function restore(): void {
  const from = readState(new URLSearchParams(location.search));
  query = from.q;
  only = from.source;
  range = from.range;
  undated = from.undated;
  workspace = from.workspace;
  run(query);
}

onMount(() => {
  void workspaceStore.start();
  if (location.search) restore();
  window.addEventListener("popstate", restore);
  return () => {
    window.removeEventListener("popstate", restore);
    clearTimeout(urlTimer);
  };
});

function openFirst(event: KeyboardEvent): void {
  const first = hits[0];
  if (event.key === "Enter" && first) openItem(first, platform);
}

/** "Paperless · PDF · Invoice", without the parts that are missing; the date follows. */
function meta(hit: Hit): string {
  // Servers before type labels sent only `kind`.
  const type = hit.type_label ?? displayType(hit.kind, hit.title).label;
  return [app.label(hit.source), type, hit.doc_type].filter(Boolean).join(" · ");
}

onMount(() => {
  // "/" jumps to the search field from anywhere on the page.
  function focusSearch(event: KeyboardEvent): void {
    const target = event.target as HTMLElement | null;
    const typing = target?.closest("input, textarea, select, [contenteditable]");
    if (event.key === "/" && !typing && !event.metaKey && !event.ctrlKey) {
      event.preventDefault();
      input?.focus();
    }
  }
  window.addEventListener("keydown", focusSearch);
  return () => window.removeEventListener("keydown", focusSearch);
});

// Which ends of the source row hide pills; drives the scroll buttons.
let filterEdges = $state<Edges>({ start: false, end: false });

// Keep the active filter visible when the row scrolls sideways.
$effect(() => {
  void only;
  revealInRow(filterRow?.querySelector('[aria-pressed="true"]') ?? null);
});

/** The long placeholder doesn't fit a phone-width field. */
const LONG_PLACEHOLDER = "Search everything, in any language";
let placeholder = $state(LONG_PLACEHOLDER);
onMount(() => {
  const wide = matchMedia("(min-width: 700px)");
  const pick = (): void => {
    placeholder = wide.matches ? LONG_PLACEHOLDER : "Search everything";
  };
  pick();
  wide.addEventListener("change", pick);
  return () => wide.removeEventListener("change", pick);
});

const askable = $derived(app.canAsk && !usingOffline);
</script>

<svelte:head><title>Findling</title></svelte:head>

<div class="search-page" class:with-answer={app.canAsk}>
  <div class="top">
    <div class="field">
      <span class="lead"><Icon name="search" size={20} /></span>
      <!-- svelte-ignore a11y_autofocus -->
      <input
        bind:this={input}
        type="search"
        {placeholder}
        aria-label="Search"
        autocomplete="off"
        enterkeyhint="search"
        autofocus
        bind:value={query}
        oninput={typed}
        onkeydown={openFirst}
      />
      <span class="trail">
        <span class="clear" class:hidden={!query}>
          <IconButton icon="x" label="Clear search" onclick={clear} />
        </span>
        <span class="kbd-hint"><kbd>↵</kbd> open first</span>
        {#if app.canAsk}
          <Button
            size="sm"
            onclick={askQuestion}
            busy={answer?.busy}
            disabled={!askable || !query.trim()}
          >
            Ask
          </Button>
        {/if}
      </span>
    </div>

    <div class="filter-bar">
      <TimeRangeFilter {range} {undated} onchange={chooseRange} />
      <div class="filter-scroll">
        <div
          class="filters"
          role="group"
          aria-label="Filter by source"
          bind:this={filterRow}
          use:scrollFade={(edges) => (filterEdges = edges)}
          use:dragScroll
        >
          {#if sources.length > 0}
            <Pill
              active={only === null}
              count={result ? countLabel(tally.total, tally.lowerBound) : undefined}
              onclick={() => chooseSource(null)}
            >
              All
            </Pill>
            {#each sources as source (source)}
              <Pill
                active={only === source}
                color={sourceColor(source, app.sources)}
                count={result
                  ? countLabel(tally.bySource.get(source) ?? 0, tally.lowerBound)
                  : undefined}
                onclick={() => chooseSource(only === source ? null : source)}
              >
                {app.label(source)}
              </Pill>
            {/each}
          {/if}
        </div>
        {#if filterEdges.start}
          <button
            type="button"
            class="row-scroll start"
            aria-label="Scroll sources left"
            title="Scroll sources left"
            onclick={() => filterRow && scrollByPage(filterRow, -1)}
          >
            <Icon name="chevron-left" size={16} />
          </button>
        {/if}
        {#if filterEdges.end}
          <button
            type="button"
            class="row-scroll end"
            aria-label="Scroll sources right"
            title="Scroll sources right"
            onclick={() => filterRow && scrollByPage(filterRow, 1)}
          >
            <Icon name="chevron-right" size={16} />
          </button>
        {/if}
      </div>
    </div>

    {#if workspaceStore.list.length > 0 || workspace !== null}
      <WorkspaceBar search={current} onchoose={chooseWorkspace} />
    {/if}

    <p class="status num" aria-live="polite">
      {#if usingOffline}<Badge tone="warn">Results from your offline copy</Badge>{/if}
      {#if error}
        <span class="bad">{error}</span>
      {:else if loading}
        Searching…
      {:else if result && hits.length === 0 && ownMatches.length === 0}
        {#if result.query.trim()}Nothing found for “{result.query}”{:else if range === null}Nothing in this workspace yet{:else}Nothing in this time range{/if}
      {:else if result}
        {#if hits.length < matching}{hits.length}{" of "}{/if}{countLabel(
          Math.max(matching, hits.length),
          tally.lowerBound,
        )}
        {Math.max(matching, hits.length) === 1 ? "result" : "results"} · {Math.round(result.took_ms)} ms
      {/if}
    </p>
  </div>

  {#if app.canAsk}
    <aside class="answer" class:empty={!answer} aria-live="polite" aria-label="Answer">
      <p class="eyebrow">Answer</p>
      {#if answer}
        <p class="answer-text">
          {#each parts(answer.text, answer.sources) as part, i (i)}
            {#if "text" in part}{part.text}{:else if part.cite && hasLink(part.cite)}<sup><a
                  {...linkAttributes(part.cite, platform)}
                  title={part.cite.title}>{part.number}</a
                ></sup>{:else}<sup title={part.cite?.title}>{part.number}</sup>{/if}
          {/each}
          {#if answer.busy}<span class="cursor" aria-hidden="true">▍</span>{/if}
        </p>
        {#if answer.sources.length > 0 && !answer.busy}
          <p class="eyebrow sub">Sources</p>
          <ol>
            {#each answer.sources as cite (cite.number)}
              <li value={cite.number}>
                {#if hasLink(cite)}
                  <a {...linkAttributes(cite, platform)}>{cite.title}</a>
                {:else}
                  {cite.title}
                {/if}
                <span class="muted">{app.label(cite.source)}</span>
              </li>
            {/each}
          </ol>
        {/if}
      {:else}
        <p class="muted">Ask a question to get an answer with sources.</p>
      {/if}
    </aside>
  {/if}

  <section class="results" aria-label="Results" aria-busy={loading}>
    {#if slow}
      <ul class="list">
        {#each [0, 1, 2, 3] as row (row)}
          <li class="hit skeleton-row">
            <Skeleton width="55%" height="16px" />
            <Skeleton width="30%" height="11px" />
            <Skeleton width="92%" height="12px" />
            <Skeleton width="70%" height="12px" />
          </li>
        {/each}
      </ul>
    {:else}
      {#if ownMatches.length > 0}
        <ul class="list" class:stale={loading}>
          {#each ownMatches as match (match.part)}
            <li class="hit">
              <a class="title" href="/workspaces/?id={workspace}">
                {match.part === "job_ad" ? "Job ad" : "Company notes"}
              </a>
              <p class="meta">In this workspace</p>
              <!-- highlight() escapes everything except <mark> -->
              <p class="snippet">{@html highlight(match.snippet)}</p>
            </li>
          {/each}
        </ul>
      {/if}
      <ul class="list" class:stale={loading}>
        {#each hits as hit (`${hit.source}:${hit.id}`)}
          {@const pin = offlineCopy.pinFor(hit)}
          {@const key = `${hit.source}:${hit.id}`}
          {@const date = formatDate(hit.date ?? hit.updated)}
          {@const percent = showScores ? matchPercent(hit.score) : null}
          <li class="hit">
            <div class="head">
              {#if hasLink(hit)}
                <a class="title" {...linkAttributes(hit, platform)}>{hit.title}</a>
              {:else}
                <span class="title">{hit.title}</span>
              {/if}
              {#if pin}
                <Button variant="quiet" size="sm" onclick={() => offlineCopy.open(pin)}>
                  <Icon name="external" size={14} /> Open offline copy
                </Button>
              {:else if !usingOffline && app.pinnable.includes(hit.source)}
                <Button
                  variant="quiet"
                  size="sm"
                  busy={offlineCopy.pinning === key}
                  disabled={offlineCopy.pinning !== null}
                  onclick={() => keep(hit)}
                >
                  <Icon name="download" size={14} /> Keep offline
                </Button>
              {/if}
              {#if !usingOffline && workspaceStore.list.length > 0}
                <span class="to-workspace" class:held={workspaceStore.list.some((w) => holds(w, hit))}>
                  <IconButton
                    icon="briefcase"
                    label="Add to workspace"
                    aria-expanded={adding === key}
                    onclick={() => (adding = adding === key ? null : key)}
                  />
                </span>
              {/if}
            </div>
            <p class="meta">
              <span class="dot" style:background={sourceColor(hit.source, app.sources)}></span>
              <span class="meta-text"
                >{meta(hit)}{#if date}{" · "}<span class="num">{date}</span>{/if}{#if !hasLink(hit)}{" · "}<span
                    class="no-link"
                    title="This source has no link for its items. For mail, add your webmail's address as the source's webmail link."
                    >no link</span
                  >{/if}</span
              >
              {#if percent !== null}
                <span class="score" title="Match: how well this result fits your search, compared with the others">
                  <span class="score-bar" aria-hidden="true"><span style:width="{percent}%"></span></span>
                  <span class="num">{percent}%</span><span class="visually-hidden"> match</span>
                </span>
              {/if}
            </p>
            <!-- highlight() escapes everything except <mark> -->
            <p class="snippet">{@html highlight(hit.snippet)}</p>
            {#if adding === key}
              <AddToWorkspace {hit} scope={workspace} onclose={() => (adding = null)} />
            {/if}
          </li>
        {/each}
      </ul>
      <div use:nearView>
        <ResultsFooter
          state={listEnd({ hits: hits.length, hasMore: shown?.hasMore ?? false, searching: loading, failed: moreFailed })}
          count={hits.length}
          offline={usingOffline}
          onretry={loadMore}
        />
      </div>
    {/if}
  </section>
  <BackToTop focusTarget={input} />
</div>

<style>
  .search-page {
    display: grid;
    grid-template-areas:
      "top"
      "answer"
      "results";
    grid-template-columns: minmax(0, 1fr);
    max-width: 48rem;
    margin: 0 auto;
  }
  .top {
    grid-area: top;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--sp-3);
  }
  .results {
    grid-area: results;
  }

  /* Search field */
  .field {
    position: relative;
    display: flex;
    align-items: center;
    min-height: 52px;
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r);
    transition: border-color var(--ease);
  }
  .field:focus-within {
    border-color: var(--accent);
    outline: 2px solid color-mix(in srgb, var(--accent) 25%, transparent);
    outline-offset: 0;
  }
  .lead {
    padding: 0 var(--sp-2) 0 var(--sp-4);
    color: var(--muted);
  }
  input {
    flex: 1;
    min-width: 0;
    height: 50px;
    border: none;
    background: transparent;
    color: var(--fg);
    font-size: var(--t-lg);
    outline: none;
  }
  input::placeholder {
    color: var(--muted);
  }
  input::-webkit-search-cancel-button {
    appearance: none;
  }
  /* Always in place, only hidden, so the field never reflows while typing. */
  .clear.hidden {
    visibility: hidden;
  }
  .trail {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    padding: 0 var(--sp-2);
  }
  .kbd-hint {
    display: none;
    color: var(--muted);
    font-size: var(--t-xs);
    white-space: nowrap;
  }

  /* Filter row: scrolls sideways when the pills don't fit. On phones it runs
     to the screen edges, with the first pill aligned to the search field. The
     edges fade while there is more to scroll to. */
  /* The time filter stays put; the source pills scroll beside it. */
  .filter-bar {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-width: 0;
  }
  .filter-scroll {
    position: relative;
    flex: 1;
    min-width: 0;
  }
  .filter-bar .filters {
    margin-left: -4px;
    padding-left: 4px;
  }
  /* Round buttons over the faded edges, only on a side with more pills. */
  .row-scroll {
    position: absolute;
    top: 50%;
    display: grid;
    place-items: center;
    width: 28px;
    height: 28px;
    padding: 0;
    border: 1px solid var(--line);
    border-radius: 50%;
    background: var(--surface);
    color: var(--fg);
    box-shadow: 0 1px 3px rgb(0 0 0 / 0.15);
    transform: translateY(-50%);
    cursor: pointer;
  }
  .row-scroll:hover {
    background: var(--surface-2);
  }
  .row-scroll.start {
    left: 0;
  }
  /* On phones the row runs to the screen edge, so the button sits in its fade. */
  .row-scroll.end {
    right: calc(4px - var(--sp-4));
  }
  .filters {
    --fade: 28px;
    display: flex;
    gap: var(--sp-2);
    min-height: var(--chip-h);
    overflow-x: auto;
    overscroll-behavior-x: contain;
    -webkit-overflow-scrolling: touch;
    scroll-snap-type: x proximity;
    scroll-padding-inline: var(--sp-4);
    scrollbar-width: none;
    /* Room for the focus ring, which the scroller would otherwise clip. */
    margin: -4px calc(-1 * var(--sp-4));
    padding: 4px var(--sp-4);
  }
  .filters::-webkit-scrollbar {
    display: none;
  }
  .filters :global(.pill) {
    scroll-snap-align: start;
  }
  /* Mouse and trackpad: the wheel scrolls the row (see scrollFade), the edge
     fade and scroll buttons show there is more; no scrollbar, which would push the chips up out of
     line with the time chip. Snapping would fight each wheel step. */
  @media (hover: hover) and (pointer: fine) {
    .filters {
      scroll-snap-type: none;
    }
    /* A mouse can drag the row (see dragScroll). */
    .filters:global([data-fade-start]),
    .filters:global([data-fade-end]) {
      cursor: grab;
    }
    .filters:global([data-dragging]) {
      cursor: grabbing;
      user-select: none;
    }
    .filters:global([data-dragging]) :global(.pill) {
      cursor: grabbing;
    }
  }
  .filters:global([data-fade-end]) {
    mask-image: linear-gradient(to right, #000 calc(100% - var(--fade)), transparent);
  }
  .filters:global([data-fade-start]) {
    mask-image: linear-gradient(to right, transparent, #000 var(--fade));
  }
  .filters:global([data-fade-start][data-fade-end]) {
    mask-image: linear-gradient(
      to right,
      transparent,
      #000 var(--fade),
      #000 calc(100% - var(--fade)),
      transparent
    );
  }
  .status {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
    min-height: 22px;
    color: var(--muted);
    font-size: var(--t-sm);
  }
  .bad {
    color: var(--bad);
  }

  /* Results */
  .list {
    list-style: none;
    margin: var(--sp-2) 0 0;
    padding: 0;
    transition: opacity var(--ease);
  }

  .stale {
    opacity: 0.55;
  }
  .hit {
    display: grid;
    gap: 3px;
    padding: var(--sp-4) 0;
    border-top: 1px solid var(--line);
  }
  .skeleton-row {
    gap: var(--sp-2);
  }
  .head {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--sp-3);
  }
  .head :global(.btn) {
    flex: none;
    margin: -4px -8px 0 0;
  }
  .to-workspace {
    flex: none;
    margin: -6px -8px 0 auto;
  }
  .to-workspace.held :global(.icon-btn) {
    color: var(--accent);
  }
  .title {
    font-size: var(--t-base);
    font-weight: 600;
    color: var(--fg);
    overflow-wrap: anywhere;
  }
  a.title:hover {
    color: var(--accent);
  }
  .no-link {
    cursor: help;
    text-decoration: underline dotted;
  }
  .meta {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--muted);
    font-size: var(--t-sm);
  }
  .meta-text {
    min-width: 0;
  }
  .score {
    flex: none;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    margin-left: auto;
    padding-left: var(--sp-2);
    font-size: var(--t-xs);
    font-weight: 600;
    cursor: help;
  }
  .score .num {
    min-width: 4ch;
    text-align: right;
  }
  .score-bar {
    width: 28px;
    height: 4px;
    border-radius: 2px;
    background: var(--line);
    overflow: hidden;
  }
  .score-bar > span {
    display: block;
    height: 100%;
    background: var(--accent);
  }
  .dot {
    flex: none;
    width: 7px;
    height: 7px;
    border-radius: 50%;
    flex: none;
  }
  .snippet {
    display: -webkit-box;
    -webkit-line-clamp: 2;
    line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
    font-size: var(--t-md);
    color: color-mix(in srgb, var(--fg) 82%, var(--muted));
    overflow-wrap: anywhere;
  }

  /* Answer: a panel above the results, or a column beside them on desktop. */
  .answer {
    grid-area: answer;
    margin-top: var(--sp-4);
    padding: var(--sp-4) var(--sp-5);
    border-radius: var(--r);
    background: var(--accent-soft);
  }
  .answer.empty {
    display: none;
  }
  .eyebrow {
    margin-bottom: var(--sp-2);
    color: var(--accent);
    font-size: var(--t-xs);
    font-weight: 700;
    letter-spacing: 0.07em;
    text-transform: uppercase;
  }
  .eyebrow.sub {
    margin: var(--sp-4) 0 var(--sp-1);
    color: var(--muted);
  }
  .answer-text {
    line-height: 1.6;
    white-space: pre-wrap;
  }
  sup {
    line-height: 0;
    font-size: 0.7em;
    font-weight: 600;
    padding: 0 1px;
  }
  .answer ol {
    margin: 0;
    padding-left: 1.3rem;
    font-size: var(--t-sm);
    display: grid;
    gap: var(--sp-1);
  }
  .answer li span {
    margin-left: var(--sp-1);
  }
  .cursor {
    opacity: 0.6;
  }

  @media (min-width: 700px) {
    .kbd-hint {
      display: inline;
    }
    .filters {
      margin: -4px -4px;
      padding: 4px 4px;
      scroll-padding-inline: 4px;
    }
    .row-scroll.end {
      right: 0;
    }
  }

  @media (min-width: 1100px) {
    .search-page.with-answer {
      max-width: 72rem;
      grid-template-areas:
        "top top"
        "results answer";
      grid-template-columns: minmax(0, 1fr) 320px;
      column-gap: var(--sp-6);
    }
    .with-answer .answer,
    .with-answer .answer.empty {
      display: block;
      align-self: start;
      position: sticky;
      top: var(--sp-6);
      margin-top: var(--sp-2);
      min-height: 12rem;
      background: var(--surface);
      border: 1px solid var(--line);
      border-radius: var(--r);
    }
  }
</style>
