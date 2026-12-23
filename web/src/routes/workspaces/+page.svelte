<script lang="ts">
import { onMount } from "svelte";
import { goto } from "$app/navigation";
import { page } from "$app/state";
import Button from "#lib/ui/Button.svelte";
import Input from "#lib/ui/Input.svelte";
import Notice from "#lib/ui/Notice.svelte";
import Page from "#lib/ui/Page.svelte";
import { workspaceStore } from "#lib/workspaceStore.svelte.ts";
import { failure } from "#lib/workspaces.ts";
import WorkspaceDetail from "./WorkspaceDetail.svelte";

let name = $state("");
let busy = $state(false);
let error = $state("");

const id = $derived(page.url.searchParams.get("id"));
const chosen = $derived(workspaceStore.get(id));

onMount(() => void workspaceStore.start());

async function create(): Promise<void> {
  busy = true;
  error = "";
  try {
    const made = await workspaceStore.create(name);
    name = "";
    await goto(`/workspaces/?id=${made.id}`);
  } catch (e) {
    error = failure(e);
  } finally {
    busy = false;
  }
}

function count(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}
</script>

<svelte:head><title>{chosen?.name ?? "Workspaces"} · Findling</title></svelte:head>

{#if chosen}
  {#key chosen.id}
    <WorkspaceDetail workspace={chosen} />
  {/key}
{:else}
  <Page
    title="Workspaces"
    description="One per application: the job ad, the CV you sent, emails, company notes and saved searches."
  >
    {#if id && workspaceStore.loaded}
      <Notice tone="warn">This workspace no longer exists.</Notice>
    {/if}
    <form
      class="create"
      onsubmit={(e) => {
        e.preventDefault();
        void create();
      }}
    >
      <Input
        aria-label="Name of the new workspace"
        placeholder="Company or position"
        maxlength={200}
        bind:value={name}
      />
      <Button type="submit" {busy} disabled={!name.trim()}>Create</Button>
    </form>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    {#if !workspaceStore.loaded}
      <p class="muted">Loading…</p>
    {:else if workspaceStore.list.length === 0}
      <p class="muted">No workspaces yet.</p>
    {:else}
      <ul class="list">
        {#each workspaceStore.list as workspace (workspace.id)}
          <li>
            <a href="/workspaces/?id={workspace.id}">{workspace.name}</a>
            <span class="muted num">
              {count(workspace.items.length, "item", "items")} · {count(
                workspace.searches.length,
                "saved search",
                "saved searches",
              )}
            </span>
          </li>
        {/each}
      </ul>
    {/if}
  </Page>
{/if}

<style>
  .create {
    display: flex;
    gap: var(--sp-2);
  }
  .error {
    color: var(--bad);
  }
  .list {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .list li {
    display: grid;
    gap: 2px;
    padding: var(--sp-3) 0;
    border-top: 1px solid var(--line);
  }
  .list a {
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .list span {
    font-size: var(--t-sm);
  }
</style>
