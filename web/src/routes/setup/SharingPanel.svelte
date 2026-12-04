<script lang="ts">
import type { Status, StatusSource, Visibility } from "#lib/app.svelte.ts";
import { apiFetch, problem } from "#lib/http.ts";
import Button from "#lib/ui/Button.svelte";
import Checkbox from "#lib/ui/Checkbox.svelte";
import FieldBox from "#lib/ui/Field.svelte";
import Notice from "#lib/ui/Notice.svelte";
import Select from "#lib/ui/Select.svelte";

let {
  source,
  users,
  isAdmin,
  sensitive,
  onsaved,
  oncancel,
}: {
  source: StatusSource;
  /** Every account's user name. */
  users: string[];
  isAdmin: boolean;
  /** Private data such as mail: confirm before sharing it with everyone. */
  sensitive: boolean;
  onsaved: (status: Status) => void;
  oncancel: () => void;
} = $props();

// The panel opens fresh for each edit, so starting from the current values is enough.
// svelte-ignore state_referenced_locally
let visibility = $state<Visibility>(source.visibility);
// svelte-ignore state_referenced_locally
let chosen = $state<string[]>([...source.shared_with]);
// svelte-ignore state_referenced_locally
let owner = $state(source.owner ?? "");
let busy = $state(false);
let error = $state("");

const others = $derived(users.filter((u) => u !== owner));

async function save(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (
    visibility === "everyone" &&
    source.visibility !== "everyone" &&
    sensitive &&
    !confirm(`${source.label} holds private data such as mail. Let everyone with an account find it?`)
  ) {
    return;
  }
  busy = true;
  error = "";
  const body: Record<string, unknown> = {
    visibility,
    shared_with: visibility === "users" ? chosen.filter((u) => u !== owner) : [],
  };
  if (isAdmin && owner && owner !== source.owner) body.owner = owner;
  const response = await apiFetch(`/api/v1/sources/${source.name}/access`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  busy = false;
  if (!response.ok) {
    error = await problem(response);
    return;
  }
  onsaved(await response.json());
}
</script>

<form class="panel" onsubmit={save}>
  {#if source.pinned}
    <Notice tone="info">Who sees this source is set in findling.toml; change it there.</Notice>
  {/if}
  <FieldBox label="Who finds its items">
    <Select bind:value={visibility} disabled={source.pinned}>
      <option value="private">Only {owner === "" ? "the owner" : owner}</option>
      <option value="users">The owner and people I choose</option>
      <option value="everyone">Everyone with an account</option>
    </Select>
  </FieldBox>
  {#if visibility === "users"}
    {#if others.length === 0}
      <p class="muted small">There are no other accounts yet.</p>
    {:else}
      <fieldset>
        <legend class="small">Share with</legend>
        {#each others as user (user)}
          <Checkbox bind:group={chosen} value={user}>{user}</Checkbox>
        {/each}
      </fieldset>
    {/if}
  {/if}
  {#if isAdmin}
    <FieldBox label="Owner" hint="Only the owner and admins change who sees a source.">
      <Select bind:value={owner} disabled={source.pinned}>
        {#if source.owner === null}<option value="" disabled>No owner (account deleted)</option>{/if}
        {#each users as user (user)}
          <option value={user}>{user}</option>
        {/each}
      </Select>
    </FieldBox>
  {/if}
  {#if error}<Notice tone="bad">{error}</Notice>{/if}
  <div class="buttons">
    <Button type="submit" size="sm" {busy} disabled={source.pinned}>Save</Button>
    <Button size="sm" variant="quiet" onclick={oncancel}>Cancel</Button>
  </div>
</form>

<style>
  .panel {
    display: grid;
    gap: var(--sp-3);
    padding-top: var(--sp-3);
  }
  fieldset {
    display: grid;
    gap: 6px;
    border: none;
    margin: 0;
    padding: 0;
  }
  legend {
    margin-bottom: 6px;
    color: var(--muted);
  }
  .buttons {
    display: flex;
    gap: var(--sp-2);
  }
</style>
