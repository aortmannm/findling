<script lang="ts">
import { formatDateTime } from "../format.ts";
import { offlineCopy } from "../offlineCopy.svelte.ts";
import Button from "./Button.svelte";
import ProgressBar from "./ProgressBar.svelte";
import StatusDot from "./StatusDot.svelte";

/** `compact` is the sidebar version: shorter texts, same state. */
let { compact = false }: { compact?: boolean } = $props();

const tone = $derived(
  !offlineCopy.secure ? "warn" : offlineCopy.stored > 0 ? "good" : ("off" as const),
);
const line = $derived.by(() => {
  if (!offlineCopy.secure) return compact ? "Offline copy needs HTTPS" : "Offline use needs HTTPS.";
  if (offlineCopy.stored === 0 && offlineCopy.syncing)
    return compact ? "Fetching offline copy…" : "Fetching the offline copy. On a new device this takes a minute or two.";
  if (offlineCopy.stored === 0 && offlineCopy.interrupted)
    return compact ? "Offline copy: retrying…" : "The offline copy could not be fetched yet. Seekloft keeps trying.";
  if (offlineCopy.stored === 0 && !offlineCopy.synced)
    return compact ? "No offline copy yet" : "No offline copy on this device yet.";
  if (offlineCopy.stored === 0)
    return compact ? "No offline copy yet" : "Nothing to keep offline yet: connect a service first.";
  const items = `${offlineCopy.stored.toLocaleString()} items`;
  if (offlineCopy.remaining > 0) {
    const left = offlineCopy.remaining.toLocaleString();
    return compact
      ? `Offline copy · ${items}, ${left} to go`
      : `Fetching the offline copy: ${items} stored, ${left} to go.`;
  }
  const when = formatDateTime(offlineCopy.synced);
  if (compact) return `Offline copy · ${items}`;
  return `Offline copy on this device: ${items}${when ? `, updated ${when}` : ""}.`;
});
const model = $derived.by(() => {
  switch (offlineCopy.modelState) {
    case "ready":
      return "This device can search the copy by meaning too.";
    case "loading":
      return "Downloading the language model for searching by meaning…";
    case "failed":
      return "The language model could not be downloaded, so the copy is searched by keyword.";
    default:
      return "The copy is searched by keyword for now.";
  }
});
</script>

<div class="offline-status" class:compact>
  <p class="line">
    <StatusDot {tone} />
    <span class="num">{line}</span>
  </p>
  {#if !compact && offlineCopy.secure && offlineCopy.syncing && (offlineCopy.stored === 0 || offlineCopy.remaining > 0)}
    <ProgressBar
      value={offlineCopy.stored}
      max={offlineCopy.remaining > 0 ? offlineCopy.stored + offlineCopy.remaining : null}
      label="Offline copy download"
    />
  {/if}
  {#if !compact && offlineCopy.secure && offlineCopy.persistent !== null}
    <p class="storage muted">
      {offlineCopy.persistent
        ? "Kept on this device even when space runs low."
        : "The browser may clear it when space runs low; installing Seekloft usually prevents that."}
    </p>
  {/if}
  {#if !compact && offlineCopy.secure && offlineCopy.stored > 0}
    <p class="muted explain">
      Online, Seekloft always searches by keyword and by meaning. Without a connection, this
      device searches its copy; to search it by meaning as well, it needs a language model
      (about 235 MB, downloaded once). The installed app fetches it by itself on Wi-Fi.
    </p>
    <!-- Reserved height, so nothing jumps when the line changes or wraps. -->
    <p class="state" aria-live="polite">{model}</p>
    {#if offlineCopy.modelState === "loading"}
      <!-- Until the first bytes arrive, the bar shimmers; then it shows the share. -->
      <ProgressBar
        value={offlineCopy.modelProgress}
        max={offlineCopy.modelProgress > 0 ? 1 : null}
        label="Language model download"
      />
      {#if offlineCopy.modelProgress > 0}
        <p class="muted num percent">{Math.floor(offlineCopy.modelProgress * 100)} %</p>
      {/if}
    {/if}
    {#if offlineCopy.modelState === "failed" && offlineCopy.modelError}
      <p class="state">Reason: {offlineCopy.modelError}</p>
    {/if}
    {#if offlineCopy.modelState === "off" || offlineCopy.modelState === "failed"}
      <div>
        <Button variant="secondary" size="sm" onclick={() => offlineCopy.requestModel()}>
          {offlineCopy.modelState === "failed" ? "Try again" : "Download now (235 MB)"}
        </Button>
      </div>
    {/if}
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
  .storage,
  .explain {
    margin: var(--sp-2) 0 0;
    font-size: var(--t-sm);
  }
  .percent {
    margin: 0;
    font-size: var(--t-sm);
  }
  .state {
    min-height: calc(2 * 1.5em);
    color: var(--muted);
    font-size: var(--t-sm);
  }
</style>
