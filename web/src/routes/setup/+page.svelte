<script lang="ts">
import { onMount } from "svelte";
import { type Field, fields, type Schema, settingsFrom, valuesFrom } from "#lib/schema.ts";
import { app, type Status, type StatusSource as Source } from "#lib/app.svelte.ts";
import { formatDateTime } from "#lib/format.ts";
import { apiFetch, problem } from "#lib/http.ts";
import { progressLine } from "#lib/progress.ts";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Checkbox from "#lib/ui/Checkbox.svelte";
import FieldBox from "#lib/ui/Field.svelte";
import Icon from "#lib/ui/Icon.svelte";
import Input from "#lib/ui/Input.svelte";
import Notice from "#lib/ui/Notice.svelte";
import Page from "#lib/ui/Page.svelte";
import AccessCard, { type AccessState } from "./AccessCard.svelte";
import SharingPanel from "./SharingPanel.svelte";
import ProgressBar from "#lib/ui/ProgressBar.svelte";
import Select from "#lib/ui/Select.svelte";
import StatusDot from "#lib/ui/StatusDot.svelte";
import Switch from "#lib/ui/Switch.svelte";
import { sourceColor } from "#lib/ui/sourceColor.ts";

interface ConnectorInfo {
  type: string;
  summary: string;
  docs: string;
  settings_schema: Schema;
  /** Set when the source signs in with OAuth; the sign-in fills `token_field`. */
  oauth: { provider: string; token_field: string } | null;
  /** Private data such as mail: confirm before sharing it with everyone. */
  sensitive: boolean;
}
interface Discovered {
  type: string;
  url: string;
  first_seen: string;
  last_seen: string;
  seen_in_last_scan: boolean;
}
interface Found {
  type: string;
  url: string;
}
interface ScanJob {
  id: string;
  status: "running" | "done" | "timed_out" | "cancelled" | "failed";
  checked: number;
  total: number;
  seconds: number;
  found: Found[];
  error: string | null;
}
interface Check {
  ok: boolean;
  detail: string;
  toml: string;
  public_url: string | null;
}

let types = $state<ConnectorInfo[]>([]);
let discovered = $state<Discovered[]>([]);
let access = $state<AccessState | null>(null);
const sources = $derived(app.status?.sources ?? []);
const loadErrors = $derived(app.status?.load_errors ?? []);
let reloading = $state(false);
/** Every account's user name, to share a source with. */
let users = $state<string[]>([]);
/** The source whose sharing is being edited. */
let sharing = $state<string | null>(null);
let saving = $state(false);
let saveMessage = $state("");

/** Endpoints that change sources answer with the new status; a sync may start soon after. */
function useStatus(status: Status): void {
  app.useStatus(status);
  app.pollSoon();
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
let scan = $state<ScanJob | null>(null);
let scanError = $state("");
let scanTimer: ReturnType<typeof setTimeout> | undefined;
const scanning = $derived(scan?.status === "running");
const scanEnd: Record<Exclude<ScanJob["status"], "running">, string> = {
  done: "",
  timed_out: "The scan hit its time limit; these are the services found until then.",
  cancelled: "Scan cancelled.",
  failed: "The scan failed.",
};
let chosen = $state("");
let source = $state("");
/** The saved source being edited, or null when connecting a new one. */
let editing = $state<string | null>(null);
/** Secret settings the edited source has stored; left empty, they are kept. */
let storedSecrets = $state<string[]>([]);
let formCard = $state<HTMLElement>();
let values = $state<Record<string, string | boolean>>({});
let check = $state<Check | null>(null);
let checking = $state(false);
let copied = $state(false);

const current = $derived(types.find((t) => t.type === chosen));
const form = $derived<Field[]>(
  current ? fields(current.settings_schema).filter((f) => f.name !== current.oauth?.token_field) : [],
);

// Signing in with OAuth. Google accepts a redirect only to https or localhost; on a
// plain-http LAN address the sign-in ends on http://127.0.0.1 and the admin pastes
// that address here instead (with a "Desktop app" OAuth client).
const CALLBACK = "/api/v1/oauth/callback";
const redirectMode =
  typeof location !== "undefined" &&
  (location.protocol === "https:" || ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname));
const redirectUri = redirectMode ? `${typeof location !== "undefined" ? location.origin : ""}${CALLBACK}` : "http://127.0.0.1";
let signingIn = $state(false);
let pasting = $state(false);
let pasted = $state("");
const signedIn = $derived(
  current?.oauth != null && storedSecrets.includes(current.oauth.token_field),
);

async function signIn(): Promise<void> {
  signingIn = true;
  saveMessage = "";
  const response = await apiFetch("/api/v1/oauth/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      type: chosen,
      source,
      settings: settingsFrom(form, values),
      redirect_uri: redirectUri,
    }),
  });
  signingIn = false;
  if (!response.ok) {
    saveMessage = await problem(response);
    return;
  }
  const { authorize_url } = (await response.json()) as { authorize_url: string };
  if (redirectMode) {
    location.href = authorize_url; // Google sends the browser back to Findling
    return;
  }
  pasting = true;
  window.open(authorize_url, "_blank", "noopener");
}

async function finishSignIn(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  signingIn = true;
  const response = await apiFetch("/api/v1/oauth/finish", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url: pasted }),
  });
  signingIn = false;
  if (!response.ok) {
    saveMessage = await problem(response);
    return;
  }
  const { source: name } = (await response.json()) as { source: string };
  signedInDone(name);
}

function signedInDone(name: string): void {
  saveMessage = `Signed in. ${name} is syncing now; it appears under Sources above.`;
  pasting = false;
  pasted = "";
  chosen = "";
  editing = null;
  storedSecrets = [];
  app.pollSoon();
}

/** Back from the provider: /setup?signed_in=<source> or ?sign_in_error=<why>. */
function signInResult(): void {
  const params = new URLSearchParams(location.search);
  const name = params.get("signed_in");
  const error = params.get("sign_in_error");
  if (name) signedInDone(name);
  if (error) saveMessage = `Sign-in failed: ${error}`;
  if (name || error) history.replaceState(null, "", location.pathname);
}

onMount(() => {
  const unwatch = app.watch();
  signInResult();
  void load();
  return () => {
    unwatch();
    clearTimeout(scanTimer);
  };
});

async function load(): Promise<void> {
  const typesResponse = await apiFetch("/api/v1/connectors");
  if (typesResponse.ok) types = await typesResponse.json();
  const usersResponse = await apiFetch("/api/v1/users");
  if (usersResponse.ok) {
    users = ((await usersResponse.json()) as { username: string }[]).map((u) => u.username);
  }
  if (!app.isAdmin) return; // finding services and the access mode are for admins
  const suggestion = await apiFetch("/api/v1/discover/suggestion");
  if (suggestion.ok) hosts = ((await suggestion.json()) as { network: string | null }).network ?? "";
  await loadDiscovered();
  access = await (await fetch("/api/v1/auth/state")).json();
}

/** Services earlier scans found that aren't connected yet; kept on the server. */
async function loadDiscovered(): Promise<void> {
  const response = await apiFetch("/api/v1/discover/found");
  if (response.ok) discovered = await response.json();
}

async function dismiss(entry: Discovered): Promise<void> {
  discovered = discovered.filter((d) => d !== entry);
  await apiFetch("/api/v1/discover/found/dismiss", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ type: entry.type, url: entry.url }),
  });
}

function choose(type: string, url = ""): void {
  editing = null;
  pasting = false;
  storedSecrets = [];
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

/** Open a saved source's settings in the form; secrets are never sent, only "stored". */
async function edit(s: Source): Promise<void> {
  const response = await apiFetch(`/api/v1/sources/${s.name}/settings`);
  if (!response.ok) {
    saveMessage = `Could not load the settings of ${s.label}.`;
    return;
  }
  const saved = (await response.json()) as {
    type: string;
    settings: Record<string, unknown>;
    secrets_set: string[];
  };
  choose(saved.type);
  const type_ = types.find((t) => t.type === saved.type);
  values = valuesFrom(type_ ? fields(type_.settings_schema) : [], saved.settings);
  editing = s.name;
  source = s.name;
  storedSecrets = saved.secrets_set;
  saveMessage = "";
  formCard?.scrollIntoView({ behavior: "smooth", block: "start" });
}

/** Start a scan job, then follow it about once a second until it ends. */
async function discover(): Promise<void> {
  clearTimeout(scanTimer);
  scanError = "";
  const list = hosts.split(/[\s,]+/).filter(Boolean);
  const response = await apiFetch("/api/v1/discover/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ hosts: list }),
  });
  if (!response.ok) {
    scan = null;
    scanError = await problem(response);
    return;
  }
  scan = await response.json();
  follow();
}

function follow(): void {
  if (scan?.status !== "running") return;
  const id = scan.id;
  scanTimer = setTimeout(async () => {
    const response = await apiFetch(`/api/v1/discover/jobs/${id}`);
    if (scan?.id !== id || scan.status !== "running") return; // cancelled meanwhile
    if (response.ok) {
      scan = await response.json();
      if (scan?.status !== "running") void loadDiscovered();
      follow();
    } else {
      scanError = await problem(response);
      scan = { ...scan, status: "failed" };
    }
  }, 1_000);
}

async function cancelScan(): Promise<void> {
  if (!scan) return;
  clearTimeout(scanTimer);
  const id = scan.id;
  scan = { ...scan, status: "cancelled" };
  const response = await apiFetch(`/api/v1/discover/jobs/${id}`, { method: "DELETE" });
  if (response.ok && scan?.id === id) scan = await response.json();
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
    saveMessage = await problem(response);
    return;
  }
  useStatus(await response.json());
  saveMessage = editing
    ? `Saved. ${source} uses the new settings from its next sync.`
    : `Saved. ${source} is syncing now; it appears under Sources above.`;
  check = null;
  chosen = "";
  editing = null;
  storedSecrets = [];
}

async function removeSource(name: string): Promise<void> {
  if (!confirm(`Remove ${name} and everything Findling indexed from it?`)) return;
  const response = await apiFetch(`/api/v1/sources/${name}`, { method: "DELETE" });
  if (response.ok) useStatus(await response.json());
}

async function copy(text: string): Promise<void> {
  await navigator.clipboard.writeText(text);
  copied = true;
}

/** Who finds the source, in words. */
function audience(s: Source): string {
  const mine = s.owner !== null && s.owner === app.account?.username;
  const owner = mine ? "you" : (s.owner ?? "nobody (owner deleted)");
  if (!s.can_manage) return `Shared by ${owner}`;
  if (s.visibility === "everyone") return "Everyone finds it";
  if (s.visibility === "users" && s.shared_with.length > 0) {
    return `${mine ? "You" : owner} and ${s.shared_with.join(", ")}`;
  }
  return mine ? "Only you" : `Only ${owner}`;
}

function sensitive(s: Source): boolean {
  return types.find((t) => t.type === s.type)?.sensitive ?? false;
}

type Tone = "good" | "warn" | "bad" | "off";

/** The status dot and line for a source, in order of importance. */
function health(s: Source): { tone: Tone; text: string } {
  if (s.error) return { tone: "bad", text: s.error };
  if (!s.enabled) return { tone: "off", text: "Off: not synced, its items stay findable" };
  if (s.last_error) return { tone: "bad", text: s.last_error };
  if (s.last_sync) return { tone: "good", text: `Synced ${formatDateTime(s.last_sync)}` };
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
    {@const stored = storedSecrets.includes(field.name)}
    <FieldBox
      label={field.label}
      hint={stored ? "Stored on the server. Leave empty to keep it." : field.description || undefined}
      required={field.required && !stored}
    >
      <Input
        type={field.kind === "password" ? "password" : field.kind === "number" ? "number" : "text"}
        bind:value={values[field.name] as string}
        required={field.required && !stored}
        placeholder={stored
          ? "••••••••"
          : field.kind === "list"
            ? "comma, separated"
            : field.default != null
              ? String(field.default)
              : ""}
        autocomplete="off"
      />
    </FieldBox>
  {/if}
{/snippet}

<svelte:head><title>Sources · Findling</title></svelte:head>

<Page title="Sources" description="The services Findling reads. It only reads: nothing is ever changed there.">
  {#snippet actions()}
    {#if app.isAdmin}
      <Button variant="secondary" onclick={reload} busy={reloading} title="After editing a connector in your connectors folder">
        <Icon name="refresh" size={15} /> Reload connectors
      </Button>
    {/if}
  {/snippet}

  <Card flush>
    {#if sources.length === 0}
      <p class="empty muted">No sources configured yet. Connect a service below.</p>
    {:else}
      <ul class="sources">
        {#each sources as s (s.name)}
          {@const h = health(s)}
          <li>
            <span class="tile" style:background={sourceColor(s.name, app.sources)}>{s.label.slice(0, 1).toUpperCase()}</span>
            <div class="info">
              <p class="name">
                {s.label}
                {#if s.name !== s.type}<span class="muted type">{s.type}</span>{/if}
              </p>
              {#if !s.progress && (s.can_manage || h.tone !== "bad")}
                <p class="state" class:bad={h.tone === "bad"}>
                  <StatusDot tone={h.tone} />
                  <span>{h.text}</span>
                </p>
              {/if}
              <p class="state">
                <Icon name={s.visibility === "private" ? "lock" : "user"} size={13} />
                <span>{audience(s)}</span>
              </p>
            </div>
            {#if s.progress}
              <div class="sync">
                <ProgressBar value={s.progress.done} max={s.progress.total} label="Syncing {s.label}" />
                <p class="state num">
                  {s.progress.mode === "full" ? "Syncing" : "Updating"} · {progressLine(s.progress)}
                </p>
              </div>
            {/if}
            {#if s.can_manage}
              <div class="controls">
                <Button
                  variant="secondary"
                  size="sm"
                  onclick={() => (sharing = sharing === s.name ? null : s.name)}
                  aria-expanded={sharing === s.name}
                >Sharing</Button>
                {#if s.saved}
                  <Button variant="secondary" size="sm" onclick={() => edit(s)} disabled={s.error !== null}>Edit</Button>
                  <Button variant="danger" size="sm" onclick={() => removeSource(s.name)}>Remove</Button>
                {/if}
              </div>
              <div class="toggle">
                <Switch
                  checked={s.enabled}
                  disabled={s.error !== null}
                  label="Sync {s.label}"
                  onchange={() => switchSource(s)}
                />
              </div>
            {/if}
            {#if sharing === s.name}
              <div class="share">
                <SharingPanel
                  source={s}
                  {users}
                  isAdmin={app.isAdmin}
                  sensitive={sensitive(s)}
                  onsaved={(status) => {
                    sharing = null;
                    useStatus(status);
                  }}
                  oncancel={() => (sharing = null)}
                />
              </div>
            {/if}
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

  {#if access?.mode}
    <AccessCard bind:access />
  {/if}

  {#if app.isAdmin}
  <Card
    title="Find services"
    description="Findling checks these hosts or private networks for services it can connect. It only looks: it sends no passwords and changes nothing. A whole network takes up to a minute."
  >
    <div class="row">
      <Input bind:value={hosts} placeholder="192.0.2.0/24, nas.example" aria-label="Hosts or networks" />
      <Button variant="secondary" onclick={discover} busy={scanning}>
        {discovered.length > 0 ? "Scan again" : "Scan"}
      </Button>
    </div>
    {#if scan}
      <div class="scan">
        <ProgressBar value={scan.checked} max={scan.total} label="Scan progress" />
        <div class="scan-line">
          <p class="muted small num" aria-live="polite">
            {#if scanning}
              Checked {scan.checked.toLocaleString()} of {scan.total.toLocaleString()} · {scan.found.length} found
            {:else}
              Checked {scan.checked.toLocaleString()} of {scan.total.toLocaleString()} in {Math.round(scan.seconds)} s ·
              {scan.found.length === 0 ? "nothing found" : `${scan.found.length} found`}
            {/if}
          </p>
          {#if scanning}
            <Button size="sm" variant="secondary" onclick={cancelScan}>Cancel</Button>
          {/if}
        </div>
      </div>
      {#if scan.status !== "running" && scanEnd[scan.status] && !scanError}
        <Notice tone={scan.status === "failed" ? "bad" : "info"}>
          {scanEnd[scan.status]}{scan.error ? ` ${scan.error}` : ""}
        </Notice>
      {/if}
    {/if}
    {#if scanError}<Notice tone="bad">{scanError}</Notice>{/if}
    {#if discovered.length > 0}
      <h3 class="found-title">Found, not connected</h3>
      <ul class="found">
        {#each discovered as f (`${f.type} ${f.url}`)}
          <li>
            <span>
              <strong>{f.type}</strong> <span class="muted">at {f.url}</span>
              {#if !f.seen_in_last_scan}
                <span class="muted small">· not seen recently</span>
              {/if}
            </span>
            <span class="actions">
              <Button size="sm" variant="secondary" onclick={() => choose(f.type, f.url)}>Set up</Button>
              <Button size="sm" variant="quiet" onclick={() => dismiss(f)}>Dismiss</Button>
            </span>
          </li>
        {/each}
      </ul>
    {/if}
  </Card>
  {/if}

  <div bind:this={formCard}>
  <Card title={editing ? `Edit ${app.label(editing)}` : "Connect a service"}>
    <FieldBox label="Connector">
      <Select bind:value={chosen} onchange={() => choose(chosen)} disabled={editing !== null}>
        <option value="" disabled>Choose a connector…</option>
        {#each types as t (t.type)}
          <option value={t.type}>{t.type}: {t.summary}</option>
        {/each}
      </Select>
    </FieldBox>

    {#if current}
      <form class="form" onsubmit={runCheck}>
        <FieldBox label="Source name" hint="Lower case letters, digits and _." required>
          <Input bind:value={source} required pattern="[a-z][a-z0-9_]*" readonly={editing !== null} />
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
        {#if current.oauth}
          <Notice tone="info">
            {#if redirectMode}
              Add this <strong>authorized redirect URI</strong> to your OAuth client (type
              "Web application") in Google Cloud: <code>{redirectUri}</code>
            {:else}
              Findling runs on plain HTTP here, which {current.oauth.provider} doesn't accept as
              a redirect. Use an OAuth client of type <strong>"Desktop app"</strong>. After you
              sign in, the browser ends on a page that doesn't load
              (<code>http://127.0.0.1/?state=…</code>): copy that whole address and paste it below.
            {/if}
            See the setup guide in docs/connectors/{current.type}.md.
          </Notice>
        {/if}
        <div class="actions">
          {#if current.oauth}
            <Button onclick={signIn} busy={signingIn}>
              {signedIn ? "Sign in again" : `Sign in with ${current.oauth.provider}`}
            </Button>
            {#if signedIn}
              <Button type="submit" variant="secondary" busy={checking}>Test connection</Button>
            {/if}
          {:else}
            <Button type="submit" variant="secondary" busy={checking}>Test connection</Button>
          {/if}
          {#if editing}<Button variant="quiet" onclick={() => choose("")}>Cancel</Button>{/if}
        </div>
      </form>
      {#if pasting}
        <form class="form" onsubmit={finishSignIn}>
          <FieldBox label="Address after signing in" hint="Starts with http://127.0.0.1/?state=" required>
            <Input bind:value={pasted} required autocomplete="off" placeholder="http://127.0.0.1/?state=…&code=…" />
          </FieldBox>
          <div class="actions">
            <Button type="submit" busy={signingIn}>Finish sign-in</Button>
          </div>
        </form>
      {/if}
    {/if}

    {#if check}
      <Notice tone={check.ok ? "good" : "bad"}>{check.ok ? "✓" : "✗"} {check.detail}</Notice>
      {#if check.ok}
        <div class="save">
          <Button onclick={saveSource} busy={saving}>{editing ? "Save changes" : "Save and start syncing"}</Button>
          <p class="muted small">The token stays on the server and is never shown again.</p>
        </div>
        {#if check.toml}
          <details>
            <summary>Or put it in findling.toml yourself</summary>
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
  </div>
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
  /* Narrow lists (phones): tile, name and switch on the first line; the sync
     progress and the buttons get their own full-width lines below, so the
     status text never has to share its width with them. */
  .sources {
    container-type: inline-size;
  }
  .sources li {
    display: grid;
    grid-template-columns: 36px minmax(0, 1fr) auto;
    grid-template-areas:
      "tile info toggle"
      ". sync sync"
      ". controls controls"
      ". share share";
    align-items: start;
    column-gap: var(--sp-3);
    padding: var(--sp-3) var(--sp-4);
    border-bottom: 1px solid var(--line);
  }
  .sources li:last-child {
    border-bottom: none;
  }
  .tile {
    grid-area: tile;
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
    grid-area: info;
    min-width: 0;
  }
  .name {
    font-weight: 600;
    overflow-wrap: anywhere;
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
  .share {
    grid-area: share;
  }
  .sync {
    grid-area: sync;
    display: grid;
    gap: 6px;
    padding-top: 6px;
  }
  .scan {
    display: grid;
    gap: var(--sp-2);
  }
  .scan-line {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-3);
    min-height: 30px;
  }
  .controls {
    grid-area: controls;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--sp-2);
    padding-top: var(--sp-2);
  }
  .toggle {
    grid-area: toggle;
    display: flex;
    padding-top: 1px;
  }
  /* Wide enough for the buttons next to the name: one line per source. */
  @container (min-width: 600px) {
    .sources li {
      grid-template-columns: 36px minmax(0, 1fr) auto auto;
      grid-template-areas:
        "tile info controls toggle"
        "tile sync controls toggle"
        ". share share share";
      padding: var(--sp-3) var(--sp-5);
    }
    .sync {
      padding-top: 4px;
    }
    .controls {
      padding-top: 0;
    }
    .toggle {
      padding-top: 5px;
    }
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
    flex-wrap: wrap;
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
  .found-title {
    margin: var(--sp-4) 0 var(--sp-2);
    font-size: 0.95rem;
  }
  .actions {
    display: inline-flex;
    gap: var(--sp-2);
  }
</style>
