<script lang="ts">
import { onMount } from "svelte";
import TokenPrompt from "#lib/TokenPrompt.svelte";
import { type Field, fields, type Schema, settingsFrom } from "#lib/schema.ts";
import { apiFetch } from "#lib/token.svelte.ts";

interface ConnectorInfo {
  type: string;
  summary: string;
  docs: string;
  settings_schema: Schema;
}
interface Source {
  name: string;
  type: string;
  last_sync: string | null;
  last_error: string | null;
}
interface Found {
  type: string;
  url: string;
}
interface Check {
  ok: boolean;
  detail: string;
  toml: string;
}

let types = $state<ConnectorInfo[]>([]);
let sources = $state<Source[]>([]);
let hosts = $state("");
let found = $state<Found[] | null>(null);
let searching = $state(false);
let chosen = $state("");
let source = $state("");
let values = $state<Record<string, string | boolean>>({});
let check = $state<Check | null>(null);
let checking = $state(false);
let copied = $state(false);

const current = $derived(types.find((t) => t.type === chosen));
const form = $derived<Field[]>(current ? fields(current.settings_schema) : []);

onMount(async () => {
  const [typesResponse, statusResponse] = await Promise.all([
    apiFetch("/api/v1/connectors"),
    apiFetch("/api/v1/status"),
  ]);
  if (typesResponse.ok) types = await typesResponse.json();
  if (statusResponse.ok) sources = (await statusResponse.json()).sources;
});

function choose(type: string, url = ""): void {
  chosen = type;
  source = type;
  check = null;
  const type_ = types.find((t) => t.type === type);
  const next: Record<string, string | boolean> = {};
  for (const field of type_ ? fields(type_.settings_schema) : []) {
    next[field.name] = field.kind === "boolean" ? field.default === true : "";
  }
  if (url) next.url = url;
  values = next;
}

async function discover(): Promise<void> {
  searching = true;
  const list = hosts.split(/[\s,]+/).filter(Boolean);
  const response = await apiFetch("/api/v1/discover", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hosts: list }),
  });
  found = response.ok ? await response.json() : [];
  searching = false;
}

async function runCheck(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  checking = true;
  copied = false;
  const response = await apiFetch(`/api/v1/connectors/${chosen}/check`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ source, settings: settingsFrom(form, values) }),
  });
  check = response.ok
    ? await response.json()
    : { ok: false, detail: `Check failed (${response.status}).`, toml: "" };
  checking = false;
}

async function copy(text: string): Promise<void> {
  await navigator.clipboard.writeText(text);
  copied = true;
}
</script>

{#snippet input(field: Field)}
  <label class:inline={field.kind === "boolean"}>
    {#if field.kind === "boolean"}
      <input type="checkbox" bind:checked={values[field.name] as boolean} />
    {/if}
    {field.label}{field.required ? " *" : ""}
    {#if field.kind !== "boolean"}
      <input
        type={field.kind === "password" ? "password" : field.kind === "number" ? "number" : "text"}
        bind:value={values[field.name] as string}
        required={field.required}
        placeholder={field.kind === "list"
          ? "comma, separated"
          : field.default != null
            ? String(field.default)
            : ""}
        autocomplete="off"
      />
    {/if}
    {#if field.description}<small>{field.description}</small>{/if}
  </label>
{/snippet}

<main>
  <p><a href="/">← Search</a></p>
  <h1>Setup</h1>
  <TokenPrompt />

  <section>
    <h2>Sources</h2>
    {#if sources.length === 0}
      <p class="note">No sources configured yet.</p>
    {:else}
      <ul class="sources">
        {#each sources as s (s.name)}
          <li>
            <strong>{s.name}</strong> <span class="note">{s.type}</span>
            {#if s.last_error}
              <span class="bad">{s.last_error}</span>
            {:else if s.last_sync}
              <span class="good">synced {new Date(s.last_sync).toLocaleString()}</span>
            {:else}
              <span class="note">waiting for first sync</span>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  </section>

  <section>
    <h2>Find services</h2>
    <p class="note">Recallo looks for known services on these hosts, without logging in.</p>
    <div class="row">
      <input bind:value={hosts} placeholder="192.0.2.10, nas.example" aria-label="Hosts" />
      <button onclick={discover} disabled={searching}>{searching ? "Looking…" : "Look"}</button>
    </div>
    {#if found}
      {#if found.length === 0}
        <p class="note">Nothing found.</p>
      {:else}
        <ul>
          {#each found as f (f.url)}
            <li>
              <strong>{f.type}</strong> at {f.url}
              <button onclick={() => choose(f.type, f.url)}>Set up</button>
            </li>
          {/each}
        </ul>
      {/if}
    {/if}
  </section>

  <section>
    <h2>Connect a service</h2>
    <select bind:value={chosen} onchange={() => choose(chosen)} aria-label="Connector">
      <option value="" disabled>Choose a connector…</option>
      {#each types as t (t.type)}
        <option value={t.type}>{t.type}: {t.summary}</option>
      {/each}
    </select>

    {#if current}
      <form onsubmit={runCheck}>
        <label>
          Source name
          <input bind:value={source} required pattern="[a-z][a-z0-9_]*" />
        </label>
        {#each form.filter((f) => !f.advanced) as field (field.name)}
          {@render input(field)}
        {/each}
        <details>
          <summary>Advanced</summary>
          {#each form.filter((f) => f.advanced && f.name !== "webhook_secret") as field (field.name)}
            {@render input(field)}
          {/each}
        </details>
        <button type="submit" disabled={checking}>{checking ? "Testing…" : "Test connection"}</button>
      </form>
    {/if}

    {#if check}
      <p class={check.ok ? "good" : "bad"}>{check.ok ? "✓" : "✗"} {check.detail}</p>
      {#if check.ok && check.toml}
        <p class="note">Add this to <code>recallo.toml</code> and restart Recallo:</p>
        <pre>{check.toml}</pre>
        <button onclick={() => copy(check?.toml ?? "")}>{copied ? "Copied" : "Copy"}</button>
      {/if}
    {/if}
  </section>
</main>

<style>
  :global(body) {
    margin: 0;
    font-family: system-ui, sans-serif;
    background: Canvas;
    color: CanvasText;
  }
  main {
    max-width: 44rem;
    margin: 0 auto;
    padding: 1.5rem 1rem 4rem;
  }
  h1 {
    font-size: 1.25rem;
  }
  h2 {
    font-size: 1rem;
    margin-top: 2rem;
  }
  a {
    color: #4f46e5;
  }
  input,
  select {
    font: inherit;
    padding: 0.45rem 0.6rem;
    border-radius: 0.4rem;
    border: 1px solid color-mix(in srgb, CanvasText 30%, transparent);
    background: Field;
    color: FieldText;
    box-sizing: border-box;
  }
  label {
    display: grid;
    gap: 0.25rem;
    margin: 0.8rem 0;
    font-size: 0.9rem;
  }
  label.inline {
    display: flex;
    align-items: center;
    gap: 0.5rem;
  }
  label input:not([type="checkbox"]),
  select {
    width: 100%;
  }
  small,
  .note {
    font-size: 0.8rem;
    opacity: 0.7;
  }
  .row {
    display: flex;
    gap: 0.5rem;
  }
  .row input {
    flex: 1;
  }
  button {
    font: inherit;
    padding: 0.45rem 0.9rem;
    border-radius: 0.4rem;
    border: none;
    background: #4f46e5;
    color: white;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.6;
  }
  ul {
    padding-left: 1.1rem;
  }
  li {
    margin: 0.4rem 0;
  }
  .good {
    color: #15803d;
  }
  .bad {
    color: #b91c1c;
  }
  details {
    margin: 0.5rem 0 1rem;
  }
  summary {
    cursor: pointer;
    font-size: 0.9rem;
  }
  pre {
    background: color-mix(in srgb, CanvasText 8%, transparent);
    padding: 0.8rem;
    border-radius: 0.4rem;
    overflow-x: auto;
  }
</style>
