<script lang="ts">
import type { Snippet } from "svelte";

let {
  tone = "neutral",
  children,
}: { tone?: "neutral" | "good" | "warn" | "bad" | "accent"; children: Snippet } = $props();
</script>

<span class="badge {tone}">{@render children()}</span>

<style>
  .badge {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    padding: 1px 8px;
    border-radius: var(--r-pill);
    font-size: var(--t-xs);
    font-weight: 600;
    line-height: 18px;
    white-space: nowrap;
  }
  .neutral {
    background: var(--surface-2);
    color: var(--muted);
  }
  .good {
    background: var(--good-soft);
    color: var(--good);
  }
  .warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .bad {
    background: var(--bad-soft);
    color: var(--bad);
  }
  .accent {
    background: var(--accent-soft);
    color: var(--accent);
  }
</style>
