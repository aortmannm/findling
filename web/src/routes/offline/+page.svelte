<script lang="ts">
import { offlineCopy } from "#lib/offlineCopy.svelte.ts";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Icon from "#lib/ui/Icon.svelte";
import Notice from "#lib/ui/Notice.svelte";
import OfflineStatus from "#lib/ui/OfflineStatus.svelte";
import Page from "#lib/ui/Page.svelte";

function saved(iso: string): string {
  return new Date(iso).toLocaleDateString();
}
</script>

<svelte:head><title>Kept offline · Recallo</title></svelte:head>

<Page
  title="Kept offline"
  description="Originals saved on this device, and the copy that searches without a connection."
>
  {#if !offlineCopy.secure}
    <Notice tone="warn" title="Offline use needs HTTPS">
      It turns on once Recallo is behind HTTPS (a reverse proxy with a certificate, or a VPN
      address with one).
    </Notice>
  {/if}

  <Card title="Kept items" flush>
    {#if offlineCopy.kept.length === 0}
      <p class="empty muted">
        Nothing kept yet. Use <strong>Keep offline</strong> on a search result to save the original
        on this device.
      </p>
    {:else}
      <ul class="kept">
        {#each offlineCopy.kept as pin (pin.key)}
          <li>
            <div class="what">
              <button type="button" class="open" onclick={() => offlineCopy.open(pin)}>
                {pin.title}
              </button>
              <p class="muted meta">{pin.filename} · kept <span class="num">{saved(pin.pinned)}</span></p>
            </div>
            <div class="row-actions">
              <Button variant="secondary" size="sm" onclick={() => offlineCopy.open(pin)}>
                <Icon name="external" size={14} /> Open
              </Button>
              <Button variant="quiet" size="sm" onclick={() => offlineCopy.drop(pin.key)}>Remove</Button>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>

  <Card title="Offline copy">
    <OfflineStatus />
  </Card>
</Page>

<style>
  .empty {
    padding: var(--sp-5);
    font-size: var(--t-md);
  }
  .kept {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-2) var(--sp-3);
    padding: var(--sp-3) var(--sp-5);
    border-bottom: 1px solid var(--line);
  }
  li:last-child {
    border-bottom: none;
  }
  .what {
    min-width: 0;
    flex: 1 1 14rem;
  }
  .open {
    padding: 0;
    border: none;
    background: none;
    color: var(--fg);
    font-weight: 600;
    text-align: left;
    cursor: pointer;
    overflow-wrap: anywhere;
  }
  .open:hover {
    color: var(--accent);
  }
  .meta {
    font-size: var(--t-sm);
    overflow-wrap: anywhere;
  }
  .row-actions {
    display: flex;
    gap: var(--sp-1);
  }
</style>
