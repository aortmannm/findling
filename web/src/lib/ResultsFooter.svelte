<script lang="ts">
import type { ListEndState } from "#lib/paging.ts";
import Button from "#lib/ui/Button.svelte";
import Spinner from "#lib/ui/Spinner.svelte";

let {
  state,
  count,
  offline = false,
  onretry,
}: {
  /** What the end of the list is doing; null shows nothing but keeps the region. */
  state: ListEndState | null;
  /** Results shown, for the "That's all" line. */
  count: number;
  /** The results come from the offline copy on this device. */
  offline?: boolean;
  onretry: () => void;
} = $props();
</script>

<!-- Always present, so screen readers announce each change of state. -->
<div class="footer" class:empty={state === null} aria-live="polite">
  {#if state === "loading"}
    <Spinner size={14} />
    <span>Loading more…</span>
  {:else if state === "error"}
    <span class="bad">Couldn’t load more</span>
    <span aria-hidden="true">·</span>
    <Button variant="quiet" size="sm" onclick={onretry}>Retry</Button>
  {:else if state === "end"}
    <span class="rule" aria-hidden="true"></span>
    <span class="end num"
      >That’s all · {count} {count === 1 ? "result" : "results"}{#if offline}{" "}from your offline copy{/if}</span
    >
    <span class="rule" aria-hidden="true"></span>
  {/if}
</div>

<style>
  /* Fixed height in every state, so the list doesn't jump when one replaces another. */
  .footer {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: var(--sp-2);
    min-height: 64px;
    padding: var(--sp-4) 0;
    color: var(--muted);
    font-size: var(--t-sm);
  }
  .empty {
    min-height: 0;
    padding: 0;
  }
  .bad {
    color: var(--bad);
  }
  .end {
    flex: none;
  }
  .rule {
    flex: 1;
    max-width: 4rem;
    height: 1px;
    background: var(--line);
  }
</style>
