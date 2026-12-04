<script lang="ts">
import type { Snippet } from "svelte";

let {
  active = false,
  color,
  count,
  onclick,
  children,
}: {
  active?: boolean;
  /** CSS colour of the dot before the label. */
  color?: string;
  /** A number, or a label such as "20+". */
  count?: number | string;
  onclick?: () => void;
  children: Snippet;
} = $props();
</script>

<button type="button" class="pill" class:active aria-pressed={active} {onclick}>
  {#if color}<span class="dot" style:background={color}></span>{/if}
  <span>{@render children()}</span>
  {#if count !== undefined}<span class="count num">{count}</span>{/if}
</button>

<style>
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    flex: none;
    height: var(--chip-h);
    padding: 0 var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-pill);
    background: var(--surface);
    color: var(--fg);
    font-size: var(--t-sm);
    font-weight: 500;
    white-space: nowrap;
    cursor: pointer;
    transition:
      background var(--ease),
      color var(--ease);
  }
  .pill:hover:not(.active) {
    background: var(--surface-2);
  }
  .active {
    background: var(--fg);
    border-color: var(--fg);
    color: var(--bg);
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .count {
    color: var(--muted);
    font-size: var(--t-xs);
  }
  .active .count {
    color: inherit;
    opacity: 0.7;
  }
</style>
