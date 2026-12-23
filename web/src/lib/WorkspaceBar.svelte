<script lang="ts">
/** On the search page: limit the search to a workspace, and save a search in one. */
import { type SearchState, writeState } from "./timeRange.ts";
import Button from "./ui/Button.svelte";
import Input from "./ui/Input.svelte";
import Select from "./ui/Select.svelte";
import { workspaceStore } from "./workspaceStore.svelte.ts";
import { failure, searchName } from "./workspaces.ts";

let { search, onchoose }: { search: SearchState; onchoose: (id: string | null) => void } = $props();

let saving = $state(false);
let target = $state("");
let name = $state("");
let busy = $state(false);
let message = $state("");
let failed = $state(false);

const savable = $derived(search.q.trim() !== "" || search.range !== null);

function open(): void {
  const preferred =
    workspaceStore.get(search.workspace) ?? workspaceStore.get(workspaceStore.last);
  target = (preferred ?? workspaceStore.list[0])?.id ?? "";
  name = searchName(search);
  message = "";
  saving = true;
}

async function save(): Promise<void> {
  busy = true;
  message = "";
  try {
    const workspace = await workspaceStore.saveSearch(target, name, String(writeState(search)));
    message = `Saved in ${workspace.name}`;
    failed = false;
    saving = false;
  } catch (e) {
    message = failure(e);
    failed = true;
  } finally {
    busy = false;
  }
}
</script>

<div class="bar">
  <Select
    aria-label="Search in"
    value={search.workspace ?? ""}
    onchange={(e) => onchoose(e.currentTarget.value || null)}
  >
    <option value="">Search everything</option>
    {#if search.workspace && !workspaceStore.get(search.workspace)}
      <option value={search.workspace}>Unknown workspace</option>
    {/if}
    {#each workspaceStore.list as workspace (workspace.id)}
      <option value={workspace.id}>Only in {workspace.name}</option>
    {/each}
  </Select>
  {#if workspaceStore.get(search.workspace)}
    <a href="/workspaces/?id={search.workspace}">Open</a>
  {/if}
  {#if savable && !saving && workspaceStore.list.length > 0}
    <Button variant="quiet" onclick={open}>Save search</Button>
  {/if}
</div>

{#if saving}
  <form
    class="bar"
    onsubmit={(e) => {
      e.preventDefault();
      void save();
    }}
  >
    <Input aria-label="Name of the saved search" maxlength={200} required bind:value={name} />
    <Select aria-label="Save in" bind:value={target}>
      {#each workspaceStore.list as workspace (workspace.id)}
        <option value={workspace.id}>{workspace.name}</option>
      {/each}
    </Select>
    <Button type="submit" {busy} disabled={!name.trim()}>Save</Button>
    <Button variant="quiet" onclick={() => (saving = false)}>Cancel</Button>
  </form>
{/if}
{#if message}<p class="message" class:failed role="status">{message}</p>{/if}

<style>
  .bar {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
  }
  .bar :global(.select),
  .bar :global(.input) {
    flex: 1 1 10rem;
    width: auto;
    min-width: 0;
    max-width: 22rem;
  }
  .message {
    color: var(--muted);
    font-size: var(--t-sm);
  }
  .failed {
    color: var(--bad);
  }
</style>
