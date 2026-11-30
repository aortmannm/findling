<script lang="ts">
import { onMount } from "svelte";
import { type Field, fields, type Schema, settingsFrom } from "#lib/schema.ts";
import { app } from "#lib/app.svelte.ts";
import { apiFetch } from "#lib/http.ts";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Checkbox from "#lib/ui/Checkbox.svelte";
import FieldBox from "#lib/ui/Field.svelte";
import Icon from "#lib/ui/Icon.svelte";
import Input from "#lib/ui/Input.svelte";
import Notice from "#lib/ui/Notice.svelte";
import Page from "#lib/ui/Page.svelte";
import Select from "#lib/ui/Select.svelte";
import StatusDot from "#lib/ui/StatusDot.svelte";
import Switch from "#lib/ui/Switch.svelte";
import { sourceColor } from "#lib/ui/sourceColor.ts";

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
  void app.refreshStatus();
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

type Tone = "good" | "warn" | "bad" | "off";

/** The status dot and line for a source, in order of importance. */
function health(s: Source): { tone: Tone; text: string } {
  if (s.error) return { tone: "bad", text: s.error };
  if (!s.enabled) return { tone: "off", text: "Off: not synced, its items stay findable" };
  if (s.last_error) return { tone: "bad", text: s.last_error };
  if (s.last_sync) return { tone: "good", text: `Synced ${new Date(s.last_sync).toLocaleString()}` };
  return { tone: "warn", text: "Waiting for first sync" };
}
</script>

{#snippet input(field: Field)}
  {#if field.kind === "boolean"}
    <div>
      <Checkbox bind:checked={values[field.name] as boolean}>{field.label}</Checkbox>
      {#if field.description}<p class="hint">{field.description}</p>{/if}
    </div>
  {:else}
    <FieldBox label={field.label} hint={field.description || undefined} required={field.required}>
      <Input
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
    </FieldBox>
  {/if}
{/snippet}

<svelte:head><title>Sources · Recallo</title></svelte:head>

<Page title="Sources" description="The services Recallo reads. It only reads: nothing is ever changed there.">
  {#snippet actions()}
    <Button variant="secondary" onclick={reload} busy={reloading} title="After editing a connector in your connectors folder">
      <Icon name="refresh" size={15} /> Reload connectors
    </Button>
  {/snippet}

  <Card flush>
    {#if sources.length === 0}
      <p class="empty muted">No sources configured yet. Connect a service below.</p>
    {:else}
      <ul class="sources">
        {#each sources as s (s.name)}
          {@const h = health(s)}
          <li>
            <span class="tile" style:background={sourceColor(s.name)}>{s.name.slice(0, 1).toUpperCase()}</span>
            <div class="info">
              <p class="name">{s.name} <span class="muted type">{s.type}</span></p>
              <p class="state" class:bad={h.tone === "bad"}>
                <StatusDot tone={h.tone} />
                <span>{h.text}</span>
              </p>
            </div>
            <div class="controls">
              {#if s.saved}
                <Button variant="danger" size="sm" onclick={() => removeSource(s.name)}>Remove</Button>
              {/if}
              <Switch
                checked={s.enabled}
                disabled={s.error !== null}
                label="Sync {s.name}"
                onchange={() => switchSource(s)}
              />
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>

  {#if loadErrors.length > 0}
    <Notice tone="bad" title="These connectors could not be loaded">
      <ul class="errors">
        {#each loadErrors as e (e.origin)}
          <li><code>{e.origin}</code>: {e.message}</li>
        {/each}
      </ul>
    </Notice>
  {/if}

  {#if access}
    <Card
      title="Access"
      description={access.mode === "open"
        ? "Recallo runs without login: anyone who can reach it sees everything."
        : "Signing in needs an account."}
    >
      {#if access.mode_fixed}
        <p class="muted small">The access mode is fixed in the configuration (auth.mode).</p>
      {:else}
        <form class="form" onsubmit={changeAccess}>
          <p class="muted small">
            Switch to {accessForm.mode === "open" ? "no login" : "accounts"}. This needs a setup code
            from the server (<code>recallo auth setup-code</code>){access.mode === "accounts"
              ? " or your password"
              : ""}.
          </p>
          <FieldBox label="Setup code"><Input bind:value={accessForm.code} autocomplete="off" /></FieldBox>
          {#if access.mode === "accounts"}
            <FieldBox label="Or your password">
              <Input type="password" bind:value={accessForm.current_password} autocomplete="current-password" />
            </FieldBox>
            <FieldBox label="And the two-factor code, if on">
              <Input bind:value={accessForm.totp_code} autocomplete="one-time-code" inputmode="numeric" />
            </FieldBox>
          {:else}
            <FieldBox label="Admin user name" hint="Only if no account exists yet.">
              <Input bind:value={accessForm.username} autocomplete="username" />
            </FieldBox>
            <FieldBox label="Admin password">
              <Input type="password" bind:value={accessForm.password} autocomplete="new-password" />
            </FieldBox>
          {/if}
          {#if accessForm.mode === "open"}
            <Notice tone="warn">Anyone who can reach this address will see everything Recallo indexes.</Notice>
          {/if}
          {#if accessMessage}<Notice tone="bad">{accessMessage}</Notice>{/if}
          <div><Button type="submit" variant="secondary">Switch</Button></div>
        </form>
      {/if}
    </Card>
  {/if}

  <Card
    title="Find services"
    description="Recallo checks these hosts or private networks for services it can connect. It only looks: it sends no passwords and changes nothing. A whole network takes up to a minute."
  >
    <div class="row">
      <Input bind:value={hosts} placeholder="192.0.2.0/24, nas.example" aria-label="Hosts or networks" />
      <Button variant="secondary" onclick={discover} busy={searching}>Scan</Button>
    </div>
    {#if scanError}<Notice tone="bad">{scanError}</Notice>{/if}
    {#if found}
      {#if found.length === 0}
        <p class="muted small">Nothing found.</p>
      {:else}
        <ul class="found">
          {#each found as f (f.url)}
            <li>
              <span><strong>{f.type}</strong> <span class="muted">at {f.url}</span></span>
              <Button size="sm" variant="secondary" onclick={() => choose(f.type, f.url)}>Set up</Button>
            </li>
          {/each}
        </ul>
      {/if}
    {/if}
  </Card>

  <Card title="Connect a service">
    <FieldBox label="Connector">
      <Select bind:value={chosen} onchange={() => choose(chosen)}>
        <option value="" disabled>Choose a connector…</option>
        {#each types as t (t.type)}
          <option value={t.type}>{t.type}: {t.summary}</option>
        {/each}
      </Select>
    </FieldBox>

    {#if current}
      <form class="form" onsubmit={runCheck}>
        <FieldBox label="Source name" hint="Lower case letters, digits and _." required>
          <Input bind:value={source} required pattern="[a-z][a-z0-9_]*" />
        </FieldBox>
        {#each form.filter((f) => !f.advanced) as field (field.name)}
          {@render input(field)}
        {/each}
        <details>
          <summary>Advanced</summary>
          <div class="form">
            {#each form.filter((f) => f.advanced && f.name !== "webhook_secret") as field (field.name)}
              {@render input(field)}
            {/each}
          </div>
        </details>
        <div><Button type="submit" variant="secondary" busy={checking}>Test connection</Button></div>
      </form>
    {/if}

    {#if check}
      <Notice tone={check.ok ? "good" : "bad"}>{check.ok ? "✓" : "✗"} {check.detail}</Notice>
      {#if check.ok}
        <div class="save">
          <Button onclick={saveSource} busy={saving}>Save and start syncing</Button>
          <p class="muted small">The token stays on the server and is never shown again.</p>
        </div>
        {#if check.toml}
          <details>
            <summary>Or put it in recallo.toml yourself</summary>
            <pre>{check.toml}</pre>
            <Button size="sm" variant="secondary" onclick={() => copy(check?.toml ?? "")}>
              <Icon name={copied ? "check" : "copy"} size={14} /> {copied ? "Copied" : "Copy"}
            </Button>
          </details>
        {/if}
      {/if}
    {/if}
    {#if saveMessage}<p class="muted small" role="status">{saveMessage}</p>{/if}
  </Card>
</Page>

<style>
  .empty {
    padding: var(--sp-5);
  }
  .small,
  .hint {
    font-size: var(--t-sm);
  }
  .hint {
    color: var(--muted);
    margin: 2px 0 0 24px;
  }
  .sources,
  .found,
  .errors {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .sources li {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-5);
    border-bottom: 1px solid var(--line);
  }
  .sources li:last-child {
    border-bottom: none;
  }
  .tile {
    display: grid;
    place-items: center;
    flex: none;
    width: 36px;
    height: 36px;
    border-radius: var(--r-sm);
    color: var(--bg);
    font-weight: 700;
  }
  .info {
    flex: 1;
    min-width: 0;
  }
  .name {
    font-weight: 600;
  }
  .type {
    font-weight: 400;
    font-size: var(--t-sm);
  }
  .state {
    display: flex;
    align-items: center;
    gap: 6px;
    color: var(--muted);
    font-size: var(--t-sm);
    overflow-wrap: anywhere;
  }
  .state.bad {
    color: var(--bad);
  }
  .controls {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
  }
  .errors {
    display: grid;
    gap: var(--sp-1);
    font-size: var(--t-sm);
  }
  .form {
    display: grid;
    gap: var(--sp-4);
  }
  .row {
    display: flex;
    gap: var(--sp-2);
  }
  .found li {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    padding: var(--sp-2) 0;
    border-top: 1px solid var(--line);
    overflow-wrap: anywhere;
  }
  .save {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-3);
  }
  details {
    font-size: var(--t-md);
  }
  details > .form {
    margin-top: var(--sp-3);
  }
  summary {
    cursor: pointer;
    color: var(--accent);
    font-weight: 500;
  }
  pre {
    margin: var(--sp-3) 0;
    padding: var(--sp-3);
    background: var(--surface-2);
    border-radius: var(--r-sm);
    font-size: var(--t-sm);
    overflow-x: auto;
  }
</style>
