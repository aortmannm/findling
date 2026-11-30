<script lang="ts">
import type { Snippet } from "svelte";

let {
  tone = "info",
  title,
  children,
}: { tone?: "info" | "warn" | "bad" | "good"; title?: string; children: Snippet } = $props();
</script>

<div class="notice {tone}" role={tone === "bad" ? "alert" : undefined}>
  {#if title}<p class="title">{title}</p>{/if}
  <div class="text">{@render children()}</div>
</div>

<style>
  .notice {
    padding: var(--sp-3) var(--sp-4);
    border: 1px solid;
    border-radius: var(--r-sm);
    font-size: var(--t-md);
  }
  .title {
    font-weight: 600;
    margin-bottom: 2px;
  }
  .info {
    background: var(--accent-soft);
    border-color: color-mix(in srgb, var(--accent) 25%, transparent);
  }
  .warn {
    background: var(--warn-soft);
    border-color: color-mix(in srgb, var(--warn) 30%, transparent);
  }
  .warn .title {
    color: var(--warn);
  }
  .bad {
    background: var(--bad-soft);
    border-color: color-mix(in srgb, var(--bad) 30%, transparent);
  }
  .bad .title {
    color: var(--bad);
  }
  .good {
    background: var(--good-soft);
    border-color: color-mix(in srgb, var(--good) 30%, transparent);
  }
  .good .title {
    color: var(--good);
  }
  .text :global(code) {
    background: color-mix(in srgb, var(--fg) 8%, transparent);
  }
</style>
