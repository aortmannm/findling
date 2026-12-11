<script lang="ts">
import QRCode from "qrcode";
import { onMount } from "svelte";
import { formatDateTime } from "#lib/format.ts";
import { BROWSERS, chooseBrowser, chosenBrowser, currentPlatform } from "#lib/openLink.ts";
import { apiFetch, type Me, me, postJson, problem, signOut } from "#lib/http.ts";
import Badge from "#lib/ui/Badge.svelte";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Checkbox from "#lib/ui/Checkbox.svelte";
import Field from "#lib/ui/Field.svelte";
import Input from "#lib/ui/Input.svelte";
import Notice from "#lib/ui/Notice.svelte";
import Page from "#lib/ui/Page.svelte";
import Select from "#lib/ui/Select.svelte";
import Switch from "#lib/ui/Switch.svelte";
import ThemePicker from "#lib/ui/ThemePicker.svelte";

interface Session {
  id: string;
  current: boolean;
  last_seen: string;
  agent: string;
  address: string;
}
interface Token {
  id: number;
  name: string;
  hint: string;
  scopes: string[];
  last_used: string | null;
}
interface User {
  id: number;
  username: string;
  role: string;
  totp_enabled: boolean;
}

const SCOPES = ["search", "ask", "offline", "sources", "admin"];

let account = $state<Me | null>(null);
const android = currentPlatform().android;
let browser = $state(chosenBrowser());
let sessions = $state<Session[]>([]);
let tokens = $state<Token[]>([]);
let users = $state<User[]>([]);
let message = $state("");

let totpSecret = $state("");
let totpQr = $state("");
let totpCode = $state("");
let recovery = $state<string[]>([]);
let disablePassword = $state("");

let current = $state("");
let next = $state("");

let tokenName = $state("");
let tokenScopes = $state<string[]>(["search"]);
let newToken = $state("");

let newUser = $state({ username: "", password: "", role: "user" });

const when = (iso: string | null) => formatDateTime(iso, "never");

async function load(): Promise<void> {
  account = await me();
  if (!account) return;
  sessions = await (await apiFetch("/api/v1/auth/sessions")).json();
  tokens = await (await apiFetch("/api/v1/auth/tokens")).json();
  if (account.role === "admin" && !account.must_enroll) {
    const response = await apiFetch("/api/v1/admin/users");
    if (response.ok) users = await response.json();
  }
}

onMount(load);

async function act(response: Response, ok: string): Promise<boolean> {
  message = response.ok ? ok : await problem(response);
  if (response.ok) await load();
  return response.ok;
}

async function revoke(id: string): Promise<void> {
  await act(await apiFetch(`/api/v1/auth/sessions/${id}`, { method: "DELETE" }), "Device signed out.");
}

/** The two-factor switch: on starts the setup, off asks for the password. */
let turningOff = $state(false);
let startingTotp = $state(false);

function toggleTotp(on: boolean): void {
  if (account?.totp_enabled) {
    turningOff = !on;
    return;
  }
  if (on) void startTotp();
  else {
    totpSecret = "";
    totpQr = "";
  }
}

async function startTotp(): Promise<void> {
  startingTotp = true;
  try {
    await beginTotp();
  } finally {
    startingTotp = false;
  }
}

async function beginTotp(): Promise<void> {
  const response = await apiFetch("/api/v1/auth/totp/start", { method: "POST" });
  if (!response.ok) {
    message = await problem(response);
    return;
  }
  const body = (await response.json()) as { secret: string; uri: string };
  totpSecret = body.secret;
  totpQr = await QRCode.toDataURL(body.uri, { margin: 1, width: 220 });
}

async function enableTotp(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  const response = await postJson("/api/v1/auth/totp/enable", { code: totpCode });
  if (!response.ok) {
    message = await problem(response);
    return;
  }
  recovery = ((await response.json()) as { recovery_codes: string[] }).recovery_codes;
  totpSecret = "";
  totpQr = "";
  message = "Two-factor codes are on.";
  await load();
}

async function disableTotp(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  await act(await postJson("/api/v1/auth/totp/disable", { password: disablePassword }), "Two-factor codes are off.");
  disablePassword = "";
  turningOff = false;
}

async function changePassword(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (await act(await postJson("/api/v1/auth/password", { current, new: next }), "Password changed; other devices are signed out.")) {
    current = "";
    next = "";
  }
}

async function createToken(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  const response = await postJson("/api/v1/auth/tokens", { name: tokenName, scopes: tokenScopes });
  if (!response.ok) {
    message = await problem(response);
    return;
  }
  newToken = ((await response.json()) as { token: string }).token;
  tokenName = "";
  await load();
}

async function deleteToken(id: number): Promise<void> {
  await act(await apiFetch(`/api/v1/auth/tokens/${id}`, { method: "DELETE" }), "Token deleted.");
}

async function addUser(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (await act(await postJson("/api/v1/admin/users", newUser), `Created ${newUser.username}.`)) {
    newUser = { username: "", password: "", role: "user" };
  }
}

async function deleteUser(user: User): Promise<void> {
  if (!confirm(`Delete ${user.username}?`)) return;
  await act(await apiFetch(`/api/v1/admin/users/${user.id}`, { method: "DELETE" }), `Deleted ${user.username}.`);
}
</script>

<svelte:head><title>Account · Findling</title></svelte:head>

<Page title="Account" description={account ? `Signed in as ${account.username}` : undefined}>
  {#if message}<p class="message" role="status">{message}</p>{/if}

  {#if account?.via === "open"}
    <Notice>
      Findling runs without login, so there are no accounts. To turn accounts on, use
      <a href="/setup/">Sources → Access</a> with a setup code from the server
      (<code>findling auth setup-code</code>).
    </Notice>
  {:else}
    {#if account?.must_enroll}
      <Notice tone="warn" title="Two-factor codes required">
        Admins must use two-factor codes on this Findling. Set them up below to continue.
      </Notice>
    {/if}

    <Card title="Two-factor codes" description="Strongly recommended if Findling is reachable from the internet.">
      <div class="switch-row">
        <span id="totp-label">
          {#if account?.totp_enabled}
            <Badge tone="good">On</Badge> Signing in needs a code from your authenticator app.
          {:else}
            <Badge>Off</Badge> Signing in needs only your password.
          {/if}
        </span>
        <Switch
          checked={Boolean(account?.totp_enabled && !turningOff) || Boolean(totpSecret) || startingTotp}
          disabled={startingTotp}
          label="Two-factor codes"
          onchange={toggleTotp}
        />
      </div>

      {#if account?.totp_enabled && turningOff}
        <form class="form" onsubmit={disableTotp}>
          <Field label="Your password, to turn them off">
            <Input type="password" bind:value={disablePassword} autocomplete="current-password" required />
          </Field>
          <div class="actions">
            <Button type="submit" variant="danger">Turn off</Button>
            <Button variant="quiet" onclick={() => (turningOff = false)}>Keep on</Button>
          </div>
        </form>
      {:else if totpSecret}
        <p class="muted small">Scan this with an authenticator app, then enter the code it shows.</p>
        <div class="qr">
          <img src={totpQr} alt="QR code for the authenticator app" width="200" height="200" />
          <p class="muted small">Or type the key: <code>{totpSecret}</code></p>
        </div>
        <form class="form" onsubmit={enableTotp}>
          <Field label="Code">
            <Input bind:value={totpCode} inputmode="numeric" autocomplete="one-time-code" required />
          </Field>
          <div><Button type="submit">Turn on</Button></div>
        </form>
      {/if}
      {#if recovery.length > 0}
        <Notice tone="warn" title="Recovery codes">
          Each works once if you lose your phone. Store them somewhere safe now; they won't be shown
          again.
        </Notice>
        <pre>{recovery.join("\n")}</pre>
      {/if}
    </Card>

    {#if !account?.must_enroll}
      <Card title="Signed-in devices" flush>
        <table class="table">
          <tbody>
            {#each sessions as s (s.id)}
              <tr>
                <td>
                  <span class="strong">{s.agent || "unknown device"}</span>
                  <span class="muted sub">{s.address} · last used <span class="num">{when(s.last_seen)}</span></span>
                </td>
                <td class="end">
                  {#if s.current}<Badge tone="accent">This device</Badge>{:else}<Button variant="quiet" size="sm" onclick={() => revoke(s.id)}>Sign out</Button>{/if}
                </td>
              </tr>
            {/each}
          </tbody>
        </table>
        <div class="card-foot">
          <Button variant="danger" size="sm" onclick={() => signOut(true)}>Sign out everywhere</Button>
        </div>
      </Card>

      <Card title="Password">
        <form class="form" onsubmit={changePassword}>
          <Field label="Current password">
            <Input type="password" bind:value={current} autocomplete="current-password" required />
          </Field>
          <Field label="New password" hint="At least 12 characters. Other devices are signed out.">
            <Input type="password" bind:value={next} autocomplete="new-password" required minlength={12} />
          </Field>
          <div><Button type="submit" variant="secondary">Change password</Button></div>
        </form>
      </Card>

      <Card title="API tokens" description="For scripts: send Authorization: Bearer <token>. Tokens can't manage accounts.">
        {#if tokens.length > 0}
          <div class="inset">
            <table class="table">
              <tbody>
                {#each tokens as t (t.id)}
                  <tr>
                    <td>
                      <span class="strong">{t.name}</span>
                      <span class="muted sub">…{t.hint} · {t.scopes.join(", ")} · used <span class="num">{when(t.last_used)}</span></span>
                    </td>
                    <td class="end"><Button variant="quiet" size="sm" onclick={() => deleteToken(t.id)}>Delete</Button></td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
        <form class="form" onsubmit={createToken}>
          <Field label="Name"><Input bind:value={tokenName} required placeholder="e.g. backup script" /></Field>
          <fieldset>
            <legend>Scopes</legend>
            <div class="scopes">
              {#each SCOPES.filter((s) => s !== "admin" || account?.role === "admin") as scope (scope)}
                <Checkbox value={scope} bind:group={tokenScopes}>{scope}</Checkbox>
              {/each}
            </div>
          </fieldset>
          <div><Button type="submit" variant="secondary">Create token</Button></div>
        </form>
        {#if newToken}
          <Notice tone="warn">Copy the token now; it won't be shown again.</Notice>
          <pre>{newToken}</pre>
        {/if}
      </Card>

      {#if account?.role === "admin"}
        <Card title="Users">
          <div class="inset">
            <table class="table">
              <tbody>
                {#each users as u (u.id)}
                  <tr>
                    <td>
                      <span class="strong">{u.username}</span>
                      <span class="muted sub">{u.role}{u.totp_enabled ? " · 2FA" : ""}</span>
                    </td>
                    <td class="end">{#if u.username !== account?.username}<Button variant="quiet" size="sm" onclick={() => deleteUser(u)}>Delete</Button>{/if}</td>
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
          <form class="form" onsubmit={addUser}>
            <Field label="User name"><Input bind:value={newUser.username} required /></Field>
            <Field label="Password">
              <Input type="password" bind:value={newUser.password} required minlength={12} autocomplete="new-password" />
            </Field>
            <Field label="Role">
              <Select bind:value={newUser.role}>
                <option value="user">user (search, ask)</option>
                <option value="admin">admin (also sources)</option>
              </Select>
            </Field>
            <div><Button type="submit" variant="secondary">Add user</Button></div>
          </form>
        </Card>
      {/if}
    {/if}

    <Card title="Appearance" description="Saved in this browser only.">
      <ThemePicker />
    </Card>

    {#if android}
      <Card
        title="Open links in"
        description="Results open in this browser, or in a service's own app. Android doesn't tell web pages its default browser, so pick it here. Saved on this phone only."
      >
        <Field label="Browser">
          <Select bind:value={browser} onchange={() => chooseBrowser(browser)}>
            {#each BROWSERS as option (option.pkg)}
              <option value={option.pkg}>{option.label}</option>
            {/each}
          </Select>
        </Field>
      </Card>
    {/if}

    <Card title="Sign out" description="Signing out also removes the offline copy from this device.">
      <div><Button variant="secondary" onclick={() => signOut()}>Sign out</Button></div>
    </Card>
  {/if}
</Page>

<style>
  .message {
    color: var(--muted);
    font-size: var(--t-md);
  }
  .small {
    font-size: var(--t-sm);
  }
  .switch-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sp-4);
    font-size: var(--t-md);
  }
  .form {
    display: grid;
    gap: var(--sp-4);
  }
  .actions {
    display: flex;
    gap: var(--sp-2);
  }
  .qr {
    display: grid;
    justify-items: start;
    gap: var(--sp-2);
  }
  .qr img {
    border-radius: var(--r-sm);
    background: #fff;
  }
  code,
  pre {
    overflow-wrap: anywhere;
  }
  pre {
    margin: 0;
    padding: var(--sp-3) var(--sp-4);
    background: var(--surface-2);
    border-radius: var(--r-sm);
    font-size: var(--t-md);
    white-space: pre-wrap;
    word-break: break-all;
  }
  .strong {
    display: block;
    font-weight: 600;
    overflow-wrap: anywhere;
  }
  .sub {
    display: block;
    font-size: var(--t-sm);
    overflow-wrap: anywhere;
  }
  .card-foot {
    padding: var(--sp-3) var(--sp-5);
    border-top: 1px solid var(--line);
  }
  .inset {
    margin: 0 calc(-1 * var(--sp-5));
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
  }
  fieldset {
    margin: 0;
    padding: 0;
    border: none;
  }
  legend {
    padding: 0;
    margin-bottom: 6px;
    font-size: var(--t-md);
    font-weight: 500;
  }
  .scopes {
    display: flex;
    flex-wrap: wrap;
    gap: var(--sp-2) var(--sp-5);
  }
</style>
