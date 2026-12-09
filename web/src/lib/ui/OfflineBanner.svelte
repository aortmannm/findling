<script lang="ts">
import { connection } from "../connection.svelte.ts";
import { offlineCopy } from "../offlineCopy.svelte.ts";
import Icon from "./Icon.svelte";
</script>

{#if connection.confirmed && !connection.reachable}
  <div class="banner" role="status">
    <Icon name="offline" size={16} />
    <span>
      {offlineCopy.stored > 0
        ? "You’re offline — searching your local copy"
        : "You’re offline"}
    </span>
  </div>
{/if}

<style>
  .banner {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: var(--sp-2);
    margin: calc(-1 * var(--sp-5)) calc(-1 * var(--sp-4)) var(--sp-4);
    padding: var(--sp-2) var(--sp-4);
    background: var(--warn-soft, color-mix(in srgb, var(--warn) 12%, transparent));
    color: var(--warn, #b45309);
    font-size: var(--t-sm);
    font-weight: 500;
    text-align: center;
  }
  @media (min-width: 700px) {
    .banner {
      margin: calc(-1 * var(--sp-8)) calc(-1 * var(--sp-6)) var(--sp-4);
    }
  }
  @media (min-width: 1100px) {
    .banner {
      margin: calc(-1 * var(--sp-8)) calc(-1 * var(--sp-8)) var(--sp-4);
    }
  }
</style>
