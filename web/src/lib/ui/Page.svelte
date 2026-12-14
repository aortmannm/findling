<script lang="ts">
import type { Snippet } from "svelte";

let {
  title,
  description,
  actions,
  wide = false,
  children,
}: {
  title: string;
  description?: string;
  actions?: Snippet;
  /** Wider column, for pages that are not forms. */
  wide?: boolean;
  children: Snippet;
} = $props();
</script>

<div class="page" class:wide>
  <header>
    <div>
      <h1>{title}</h1>
      {#if description}<p class="desc">{description}</p>{/if}
    </div>
    {#if actions}<div class="actions">{@render actions()}</div>{/if}
  </header>
  <div class="stack">{@render children()}</div>
</div>

<style>
  .page {
    max-width: var(--column);
    margin: 0 auto;
  }
  .wide {
    max-width: 72rem;
  }
  header {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    justify-content: space-between;
    gap: var(--sp-3);
    margin-bottom: var(--sp-6);
  }
  header > div:first-child {
    flex: 1 1 20rem;
    min-width: 0;
  }
  .desc {
    margin-top: var(--sp-1);
    color: var(--muted);
  }
  .actions {
    display: flex;
    gap: var(--sp-2);
  }
  .stack {
    display: grid;
    /* minmax(0, 1fr): an implicit `auto` track grows to its widest child's
       min-content and pushes the page past the viewport. */
    grid-template-columns: minmax(0, 1fr);
    gap: var(--sp-5);
  }
</style>
