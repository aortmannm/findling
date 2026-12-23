<script lang="ts">
import { untrack } from "svelte";
import { beforeNavigate, goto } from "$app/navigation";
import { type Hit, search } from "#lib/api.ts";
import { app } from "#lib/app.svelte.ts";
import { formatDate } from "#lib/format.ts";
import { offlineCopy } from "#lib/offlineCopy.svelte.ts";
import { currentPlatform, hasLink, linkAttributes } from "#lib/openLink.ts";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Field from "#lib/ui/Field.svelte";
import IconButton from "#lib/ui/IconButton.svelte";
import Input from "#lib/ui/Input.svelte";
import Page from "#lib/ui/Page.svelte";
import Select from "#lib/ui/Select.svelte";
import Textarea from "#lib/ui/Textarea.svelte";
import { workspaceStore } from "#lib/workspaceStore.svelte.ts";
import {
  byRole,
  failure,
  type ItemRole,
  keyOf,
  ROLES,
  searchHref,
  type Workspace,
} from "#lib/workspaces.ts";

let { workspace }: { workspace: Workspace } = $props();

const PAGE = 100;
const platform = currentPlatform();

function texts(from: Workspace) {
  return { name: from.name, job_url: from.job_url, job_ad: from.job_ad, notes: from.notes };
}

/** What the form was filled from; a field differs from it once edited. */
let saved = $state(untrack(() => texts(workspace)));
let draft = $state(untrack(() => texts(workspace)));
let saving = $state(false);
let error = $state("");
let removed = false;

/** Only the edited fields are sent, so another device's edit of the others stays. */
const edited = $derived(
  Object.fromEntries(
    Object.entries(draft).filter(([field, value]) => value !== saved[field as keyof typeof saved]),
  ),
);
const dirty = $derived(Object.keys(edited).length > 0);

// A newer version arrived: show it, unless something here isn't saved yet.
$effect(() => {
  const latest = texts(workspace);
  untrack(() => {
    if (dirty || saving) return;
    saved = latest;
    draft = { ...latest };
  });
});

beforeNavigate((navigation) => {
  if (!dirty || removed) return;
  // Closing the tab: cancelling makes the browser ask.
  if (navigation.willUnload || !confirm("Leave without saving your changes?")) navigation.cancel();
});

async function attempt(action: () => Promise<unknown>): Promise<boolean> {
  error = "";
  try {
    await action();
    return true;
  } catch (e) {
    error = failure(e);
    return false;
  }
}

async function save(): Promise<void> {
  saving = true;
  const sent = { ...edited };
  await attempt(async () => {
    const now = texts(await workspaceStore.update(workspace.id, sent));
    saved = now;
    // What was typed while saving stays, as a new edit.
    for (const field of Object.keys(now) as (keyof typeof now)[]) {
      if (!(field in sent) || draft[field] === sent[field]) draft[field] = now[field];
    }
  });
  saving = false;
}

async function remove(): Promise<void> {
  if (!confirm(`Delete the workspace ${workspace.name}? Its items stay where they are.`)) return;
  const { id } = workspace;
  removed = true;
  if (await attempt(() => workspaceStore.remove(id))) await goto("/workspaces/");
  else removed = false;
}

/** The items as the index has them now: current titles, dates and links. */
let live = $state(new Map<string, Hit>());
/** The server listed every item, so one that is missing is gone from the index. */
let complete = $state(false);

const keys = $derived(workspace.items.map(keyOf).sort().join("\n"));

$effect(() => {
  void keys;
  const request = new AbortController();
  untrack(() => void loadItems(request.signal));
  return () => request.abort();
});

async function loadItems(signal: AbortSignal): Promise<void> {
  complete = false;
  const wanted = workspace.items.map(keyOf);
  const found = new Map<string, Hit>();
  if (wanted.length === 0) return;
  try {
    for (let more = true, offset = 0; more; ) {
      const result = await search("", { workspace: workspace.id, limit: PAGE, offset, signal });
      for (const hit of result.hits) found.set(keyOf(hit), hit);
      offset += result.hits.length;
      more = (result.has_more ?? false) && result.hits.length > 0;
    }
    if (signal.aborted) return;
    live = found;
    complete = true;
  } catch {
    if (signal.aborted) return;
    const filter = { bounds: null, undated: false, keys: new Set(wanted) };
    const copy = await offlineCopy.search("", filter, wanted.length).catch(() => null);
    if (copy && !signal.aborted) live = new Map(copy.hits.map((hit) => [keyOf(hit), hit]));
  }
}
</script>

<Page title={workspace.name}>
  {#snippet actions()}
    <Button onclick={() => goto(`/?workspace=${workspace.id}`)}>
      {app.canAsk ? "Search or ask in it" : "Search in it"}
    </Button>
    <Button variant="danger" onclick={remove}>Delete</Button>
  {/snippet}

  <p><a href="/workspaces/">All workspaces</a></p>
  {#if error}<p class="error" role="alert">{error}</p>{/if}

  <Card title="Items" description="Links to the originals; nothing is copied or moved.">
    {#each byRole(workspace.items) as group (group.label)}
      <div>
        <h3>{group.label}</h3>
        <ul>
          {#each group.items as item (keyOf(item))}
            {@const hit = live.get(keyOf(item))}
            {@const date = hit ? formatDate(hit.date ?? hit.updated) : null}
            <li>
              <div class="what">
                {#if hit && hasLink(hit)}
                  <a {...linkAttributes(hit, platform)}>{hit.title}</a>
                {:else}
                  <span>{hit?.title ?? item.title}</span>
                {/if}
                <span class="muted small">
                  {app.label(item.source)}{#if date}{` · ${date}`}{/if}{#if complete && !hit}{" · no longer in the index"}{/if}
                </span>
              </div>
              <Select
                aria-label="Kind of {item.title}"
                value={item.role}
                onchange={(e) => {
                  const role = e.currentTarget.value as ItemRole;
                  void attempt(() => workspaceStore.putItem(workspace.id, item, role));
                }}
              >
                {#each ROLES as { id, label } (id)}
                  <option value={id}>{label}</option>
                {/each}
              </Select>
              <IconButton
                icon="x"
                label="Remove {item.title} from this workspace"
                onclick={() => attempt(() => workspaceStore.removeItem(workspace.id, item))}
              />
            </li>
          {/each}
        </ul>
      </div>
    {/each}
    <p class="muted small">
      To add a CV, an email or a document, <a href="/">search for it</a> and press the briefcase
      next to the result.
    </p>
  </Card>

  <Card title="Job ad and notes">
    <form
      onsubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <Field label="Name" required><Input maxlength={200} required bind:value={draft.name} /></Field>
      <Field label="Link to the job ad">
        <Input type="url" maxlength={2000} placeholder="https://" bind:value={draft.job_url} />
      </Field>
      {#if workspace.job_url}
        <p class="small">
          <a {...linkAttributes({ url: workspace.job_url }, platform)}>Open the job ad</a>
        </p>
      {/if}
      <Field label="Job ad" hint="Paste the text: ads often disappear, and this makes it searchable.">
        <Textarea rows={8} maxlength={50000} bind:value={draft.job_ad} />
      </Field>
      <Field label="Company notes">
        <Textarea rows={8} maxlength={50000} bind:value={draft.notes} />
      </Field>
      <div><Button type="submit" busy={saving} disabled={!dirty || !draft.name.trim()}>Save</Button></div>
    </form>
  </Card>

  <Card title="Saved searches">
    {#if workspace.searches.length > 0}
      <ul>
        {#each workspace.searches as entry (entry.id)}
          <li>
            <div class="what"><a href={searchHref(entry.params)}>{entry.name}</a></div>
            <IconButton
              icon="x"
              label="Delete the saved search {entry.name}"
              onclick={() => attempt(() => workspaceStore.removeSearch(workspace.id, entry.id))}
            />
          </li>
        {/each}
      </ul>
    {:else}
      <p class="muted small">Use “Save search” on the search page.</p>
    {/if}
  </Card>
</Page>

<style>
  form {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: var(--sp-4);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
    padding: var(--sp-2) 0;
    border-bottom: 1px solid var(--line);
  }
  li:last-child {
    border-bottom: none;
  }
  .what {
    flex: 1 1 12rem;
    display: grid;
    min-width: 0;
    overflow-wrap: anywhere;
  }
  .small {
    font-size: var(--t-sm);
  }
  .error {
    color: var(--bad);
  }
</style>
