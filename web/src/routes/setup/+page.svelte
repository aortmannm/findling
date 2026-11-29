<script lang="ts">
import { onMount } from "svelte";
import { type Field, fields, type Schema, settingsFrom } from "#lib/schema.ts";
import { apiFetch } from "#lib/http.ts";

interface ConnectorInfo {
  type: string;
  summary: string;
  docs: string;
  settings_schema: Schema;
}
interface Source {
  name: string;
  type: string;
  saved: boolean;
  enabled: boolean;
  error: string | null;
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
  public_url: string | null;
}

let types = $state<ConnectorInfo[]>([]);
let access = $state<{ mode: "accounts" | "open" | null; mode_fixed: boolean } | null>(null);
let accessForm = $state({ mode: "accounts", code: "", current_password: "", totp_code: "", username: "", password: "" });
let accessMessage = $state("");
let sources = $state<Source[]>([]);
let loadErrors = $state<{ origin: string; message: string }[]>([]);
let reloading = $state(false);
let saving = $state(false);
let saveMessage = $state("");

function useStatus(status: { sources: Source[]; load_errors: { origin: string; message: string }[] }): void {
  sources = status.sources;
  loadErrors = status.load_errors;
}

async function switchSource(source: Source): Promise<void> {
  const response = await apiFetch(`/api/v1/sources/${source.name}/enabled`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ enabled: !source.enabled }),
  });
  if (response.ok) useStatus(await response.json());
}

async function reload(): Promise<void> {
  reloading = true;
  const response = await apiFetch("/api/v1/connectors/reload", { method: "POST" });
  if (response.ok) useStatus(await response.json());
  reloading = false;
}
let hosts = $state("");
let found = $state<Found[] | null>(null);
let scanError = $state("");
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
  if (statusResponse.ok) useStatus(await statusResponse.json());
  const suggestion = await apiFetch("/api/v1/discover/suggestion");
  if (suggestion.ok) hosts = ((await suggestion.json()) as { network: string | null }).network ?? "";
  access = await (await fetch("/api/v1/auth/state")).json();
  if (access) accessForm.mode = access.mode === "open" ? "accounts" : "open";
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
  scanError = "";
  if (response.ok) found = await response.json();
  else {
    found = null;
    scanError = ((await response.json()) as { detail: string }).detail;
  }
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
    : { ok: false, detail: `Check failed (${response.status}).`, toml: "", public_url: null };
  // The service told us its public address: links in results should open that.
  if (check?.public_url && !values.public_url) values.public_url = check.public_url;
  checking = false;
}

async function saveSource(): Promise<void> {
  saving = true;
  saveMessage = "";
  const response = await apiFetch("/api/v1/sources", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type: chosen, source, settings: settingsFrom(form, values) }),
  });
  saving = false;
  if (!response.ok) {
    saveMessage = ((await response.json()) as { detail: string }).detail;
    return;
  }
  useStatus(await response.json());
  saveMessage = `Saved. ${source} is syncing now; it appears under Sources above.`;
  check = null;
  chosen = "";
}

async function removeSource(name: string): Promise<void> {
  if (!confirm(`Remove ${name} and everything Recallo indexed from it?`)) return;
  const response = await apiFetch(`/api/v1/sources/${name}`, { method: "DELETE" });
  if (response.ok) useStatus(await response.json());
}

async function changeAccess(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  const response = await apiFetch("/api/v1/auth/configure", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(accessForm),
  });
  if (!response.ok) {
    accessMessage = ((await response.json()) as { detail: string }).detail;
    return;
  }
  location.assign(accessForm.mode === "accounts" ? "/account/" : "/");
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

  <section>
    <h2>Sources</h2>
    {#if sources.length === 0}
      <p class="note">No sources configured yet.</p>
    {:else}
      <ul class="sources">
        {#each sources as s (s.name)}
          <li>
            <label class="switch">
              <input type="checkbox" checked={s.enabled} disabled={s.error !== null} onchange={() => switchSource(s)} />
              <strong>{s.name}</strong>
            </label>
            <span class="note">{s.type}</span>
            {#if s.saved}<button class="quiet" onclick={() => removeSource(s.name)}>remove</button>{/if}
            {#if s.error}
              <span class="bad">{s.error}</span>
            {:else if !s.enabled}
              <span class="note">off: not synced, its items stay findable</span>
            {:else if s.last_error}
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
    {#if loadErrors.length > 0}
      <p class="bad">These connectors could not be loaded:</p>
      <ul>
        {#each loadErrors as e (e.origin)}
          <li><code>{e.origin}</code>: {e.message}</li>
        {/each}
      </ul>
    {/if}
    <p>
      <button onclick={reload} disabled={reloading}>{reloading ? "Reloading…" : "Reload connectors"}</button>
      <span class="note">after editing a connector in your connectors folder</span>
    </p>
  </section>

  {#if access}
    <section>
      <h2>Access</h2>
      <p>
        {access.mode === "open"
          ? "Recallo runs without login: anyone who can reach it sees everything."
          : "Signing in needs an account."}
      </p>
      {#if access.mode_fixed}
        <p class="note">The access mode is fixed in the configuration (auth.mode).</p>
      {:else}
        <form onsubmit={changeAccess}>
          <p class="note">
            Switch to {accessForm.mode === "open" ? "no login" : "accounts"}. This needs a setup code
            from the server (<code>recallo auth setup-code</code>){access.mode === "accounts"
              ? " or your password"
              : ""}.
          </p>
          <label>Setup code <input bind:value={accessForm.code} autocomplete="off" /></label>
          {#if access.mode === "accounts"}
            <label>Or your password <input type="password" bind:value={accessForm.current_password} autocomplete="current-password" /></label>
            <label>and two-factor code, if on <input bind:value={accessForm.totp_code} autocomplete="one-time-code" /></label>
          {:else}
            <label>Admin user name (if no account exists yet) <input bind:value={accessForm.username} /></label>
            <label>Admin password <input type="password" bind:value={accessForm.password} autocomplete="new-password" /></label>
          {/if}
          {#if accessForm.mode === "open"}
            <p class="bad">Anyone who can reach this address will see everything Recallo indexes.</p>
          {/if}
          {#if accessMessage}<p class="bad">{accessMessage}</p>{/if}
          <button type="submit">Switch</button>
        </form>
      {/if}
    </section>
  {/if}

  <section>
    <h2>Find services</h2>
    <p class="note">
      Recallo checks these hosts or private networks for services it can connect. It only
      looks: it sends no passwords and changes nothing. A whole network takes up to a minute.
    </p>
    <div class="row">
      <input bind:value={hosts} placeholder="192.0.2.0/24, nas.example" aria-label="Hosts or networks" />
      <button onclick={discover} disabled={searching}>{searching ? "Scanning…" : "Scan"}</button>
    </div>
    {#if scanError}<p class="bad">{scanError}</p>{/if}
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
      {#if check.ok}
        <p>
          <button onclick={saveSource} disabled={saving}>
            {saving ? "Saving…" : "Save and start syncing"}
          </button>
        </p>
        <p class="note">The token stays on the server and is never shown again.</p>
        {#if check.toml}
          <details>
            <summary>Or put it in recallo.toml yourself</summary>
            <pre>{check.toml}</pre>
            <button onclick={() => copy(check?.toml ?? "")}>{copied ? "Copied" : "Copy"}</button>
          </details>
        {/if}
      {/if}
      {#if saveMessage}<p class="note">{saveMessage}</p>{/if}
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
  button.quiet {
    background: none;
    color: #4f46e5;
    padding: 0;
    text-decoration: underline;
    font-size: 0.85rem;
  }
  label.switch {
    display: inline-flex;
    gap: 0.4rem;
    margin: 0;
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
