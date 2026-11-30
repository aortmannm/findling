<script lang="ts">
import type { Snippet } from "svelte";

let {
  group = $bindable(),
  value,
  name,
  title,
  children,
}: { group: string; value: string; name: string; title: string; children?: Snippet } = $props();
</script>

<label class="radio-card" class:on={group === value}>
  <input type="radio" {name} {value} bind:group />
  <span class="text">
    <span class="title">{title}</span>
    {#if children}<span class="desc">{@render children()}</span>{/if}
  </span>
</label>

<style>
  .radio-card {
    display: flex;
    gap: var(--sp-3);
    align-items: flex-start;
    padding: var(--sp-3) var(--sp-4);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    cursor: pointer;
    transition:
      border-color var(--ease),
      background var(--ease);
  }
  .radio-card:hover {
    border-color: color-mix(in srgb, var(--accent) 40%, var(--line));
  }
  .on {
    border-color: var(--accent);
    background: var(--accent-soft);
  }
  input {
    margin: 3px 0 0;
    accent-color: var(--accent);
    width: 16px;
    height: 16px;
  }
  .text {
    display: grid;
    gap: 2px;
  }
  .title {
    font-weight: 600;
  }
  .desc {
    font-size: var(--t-sm);
    color: var(--muted);
  }
</style>
