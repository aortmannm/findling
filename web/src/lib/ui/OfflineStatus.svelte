<script lang="ts">
import { formatDateTime } from "../format.ts";
import { offlineCopy } from "../offlineCopy.svelte.ts";
import { uid } from "./field.ts";
import StatusDot from "./StatusDot.svelte";
import Switch from "./Switch.svelte";

/** `compact` is the sidebar version: shorter texts, same state. */
let { compact = false }: { compact?: boolean } = $props();

const switchId = uid("semantic");
const tone = $derived(
  !offlineCopy.secure ? "warn" : offlineCopy.stored > 0 ? "good" : ("off" as const),
);
const line = $derived.by(() => {
  if (!offlineCopy.secure) return compact ? "Offline copy needs HTTPS" : "Offline use needs HTTPS.";
  if (offlineCopy.stored === 0)
    return compact ? "No offline copy yet" : "Nothing to keep offline yet: connect a service first.";
  const items = `${offlineCopy.stored.toLocaleString()} items`;
  const when = formatDateTime(offlineCopy.synced);
  if (compact) return `Offline copy · ${items}`;
  return `Offline copy on this device: ${items}${when ? `, updated ${when}` : ""}.`;
});
</script>

<div class="offline-status" class:compact>
  <p class="line">
    <StatusDot {tone} />
    <span class="num">{line}</span>
  </p>
  {#if !compact && offlineCopy.secure && offlineCopy.persistent !== null}
    <p class="storage muted">
      {offlineCopy.persistent
        ? "Kept on this device even when space runs low."
        : "The browser may clear it when space runs low; installing Findling usually prevents that."}
    </p>
  {/if}
  {#if offlineCopy.secure && offlineCopy.stored > 0}
    <div class="option">
      <Switch
        checked={offlineCopy.semantic}
        onchange={(on) => offlineCopy.setSemantic(on)}
        id={switchId}
      />
      <label for={switchId} class="text">
        {#if compact}
          Search by meaning<span class="visually-hidden"> when offline</span>
        {:else}
          Search by meaning when offline (downloads a 240 MB model once)
        {/if}
      </label>
    </div>
    <!-- Reserved height, so nothing jumps when the line fills or wraps. -->
    <p class="state" aria-live="polite">{offlineCopy.modelText}</p>
  {/if}
</div>

<style>
  .offline-status {
    display: grid;
    gap: var(--sp-2);
    font-size: var(--t-md);
  }
  .compact {
    font-size: var(--t-sm);
  }
  .line {
    display: flex;
    align-items: center;
    gap: var(--sp-2);
  }
  .compact .line {
    color: var(--muted);
  }
  .option {
    display: flex;
    align-items: flex-start;
    gap: var(--sp-3);
  }
  .text {
    padding-top: 1px;
    cursor: default;
  }
  .storage {
    margin: var(--sp-2) 0 0;
    font-size: var(--t-sm);
  }
  .state {
    min-height: calc(2 * 1.5em);
    color: var(--muted);
    font-size: var(--t-sm);
  }
  .compact .state {
    min-height: 1.5em;
    font-size: var(--t-xs);
  }
</style>
