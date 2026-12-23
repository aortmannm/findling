<script lang="ts">
import { untrack } from "svelte";
import type { Hit } from "./api.ts";
import Button from "./ui/Button.svelte";
import Select from "./ui/Select.svelte";
import { workspaceStore } from "./workspaceStore.svelte.ts";
import { failure, guessRole, holds, type ItemRole, ROLES } from "./workspaces.ts";

let { hit, scope, onclose }: { hit: Hit; scope: string | null; onclose: () => void } = $props();

// Only what to start with; the user may choose otherwise.
const first = untrack(() => workspaceStore.get(scope) ?? workspaceStore.get(workspaceStore.last));
let target = $state((first ?? workspaceStore.list[0])?.id ?? "");
let role = $state<ItemRole>(untrack(() => guessRole(hit)));
let busy = $state(false);
let error = $state("");

const chosen = $derived(workspaceStore.get(target));
const held = $derived(chosen !== undefined && holds(chosen, hit));

async function change(action: () => Promise<unknown>): Promise<void> {
  busy = true;
  error = "";
  try {
    await action();
    onclose();
  } catch (e) {
    error = failure(e);
  } finally {
    busy = false;
  }
}
</script>

<form
  class="add"
  onsubmit={(e) => {
    e.preventDefault();
    void change(() => workspaceStore.putItem(target, hit, role));
  }}
>
  <Select aria-label="Workspace" bind:value={target}>
    {#each workspaceStore.list as workspace (workspace.id)}
      <option value={workspace.id}>{workspace.name}</option>
    {/each}
  </Select>
  {#if held}
    <Button
      variant="secondary"
      {busy}
      onclick={() => change(() => workspaceStore.removeItem(target, hit))}
    >
      Remove from it
    </Button>
  {:else}
    <Select aria-label="Add as" bind:value={role}>
      {#each ROLES as { id, label } (id)}
        <option value={id}>{label}</option>
      {/each}
    </Select>
    <Button type="submit" {busy}>Add</Button>
  {/if}
  <Button variant="quiet" onclick={onclose}>Cancel</Button>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
</form>

<style>
  .add {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
    margin-top: var(--sp-2);
  }
  .add :global(.select) {
    flex: 1 1 9rem;
    min-width: 0;
  }
  .error {
    flex-basis: 100%;
    color: var(--bad);
    font-size: var(--t-sm);
  }
</style>
