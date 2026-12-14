<script lang="ts">
import type { Snippet } from "svelte";

let {
  title,
  description,
  actions,
  flush = false,
  children,
}: {
  title?: string;
  description?: string;
  actions?: Snippet;
  /** No inner padding: for tables and lists that run edge to edge. */
  flush?: boolean;
  children: Snippet;
} = $props();
</script>

<section class="card" class:flush>
  {#if title}
    <header>
      <div>
        <h2>{title}</h2>
        {#if description}<p class="desc">{description}</p>{/if}
      </div>
      {#if actions}<div class="actions">{@render actions()}</div>{/if}
    </header>
  {/if}
  <div class="body">{@render children()}</div>
</section>

<style>
  .card {
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r);
    overflow: hidden;
  }
  header {
    display: flex;
    justify-content: space-between;
    align-items: flex-start;
    gap: var(--sp-3);
    padding: var(--sp-4) var(--sp-5) 0;
  }
  .flush header {
    padding-bottom: var(--sp-3);
    border-bottom: 1px solid var(--line);
  }
  h2 {
    font-size: var(--t-base);
  }
  .desc {
    margin-top: 2px;
    font-size: var(--t-sm);
    color: var(--muted);
  }
  .body {
    display: grid;
    /* One column no wider than the card, even when a child can't shrink. */
    grid-template-columns: minmax(0, 1fr);
    gap: var(--sp-4);
    padding: var(--sp-4) var(--sp-5) var(--sp-5);
  }
  .flush .body {
    display: block;
    padding: 0;
  }
</style>
