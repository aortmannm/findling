<script lang="ts">
import QRCode from "qrcode";
import { onMount } from "svelte";
import { apiFetch, type Me, me, postJson, problem, signOut } from "#lib/http.ts";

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

const SCOPES = ["search", "ask", "offline", "admin"];

let account = $state<Me | null>(null);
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

const when = (iso: string | null) => (iso ? new Date(iso).toLocaleString() : "never");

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

async function startTotp(): Promise<void> {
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

<main class="page">
  <p><a href="/">← Search</a></p>
  <h1>Account{account ? `: ${account.username}` : ""}</h1>
  {#if message}<p class="note" role="status">{message}</p>{/if}

  {#if account?.via === "open"}
    <p>
      Recallo runs without login, so there are no accounts. To turn accounts on, use
      <a href="/setup/">Setup → Access</a> with a setup code from the server
      (<code>recallo auth setup-code</code>).
    </p>
  {:else}

  {#if account?.must_enroll}
    <p class="warn">Admins must use two-factor codes on this Recallo. Set them up below to continue.</p>
  {/if}

  <h2>Two-factor codes</h2>
  {#if account?.totp_enabled}
    <p class="good">On. Signing in needs a code from your authenticator app.</p>
    <form onsubmit={disableTotp}>
      <label>Password, to turn them off
        <input type="password" bind:value={disablePassword} autocomplete="current-password" required />
      </label>
      <button type="submit">Turn off</button>
    </form>
  {:else if totpSecret}
    <p>Scan this with an authenticator app, then enter the code it shows.</p>
    <img src={totpQr} alt="QR code for the authenticator app" width="220" height="220" />
    <p class="note">Or type the key: <code>{totpSecret}</code></p>
    <form onsubmit={enableTotp}>
      <label>Code <input bind:value={totpCode} inputmode="numeric" autocomplete="one-time-code" required /></label>
      <button type="submit">Turn on</button>
    </form>
  {:else}
    <p class="note">Strongly recommended if Recallo is reachable from the internet.</p>
    <button onclick={startTotp}>Set up</button>
  {/if}
  {#if recovery.length > 0}
    <p class="warn">
      Recovery codes: each works once if you lose your phone. Store them somewhere safe now;
      they won't be shown again.
    </p>
    <pre>{recovery.join("\n")}</pre>
  {/if}

  {#if !account?.must_enroll}
    <h2>Signed-in devices</h2>
    <table>
      <tbody>
        {#each sessions as s (s.id)}
          <tr>
            <td>{s.agent || "unknown device"}<br /><span class="note">{s.address} · last used {when(s.last_seen)}</span></td>
            <td>
              {#if s.current}<span class="note">this device</span>{:else}<button class="quiet" onclick={() => revoke(s.id)}>sign out</button>{/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
    <p>
      <button class="quiet" onclick={() => signOut(true)}>Sign out everywhere</button>
    </p>

    <h2>Password</h2>
    <form onsubmit={changePassword}>
      <label>Current password <input type="password" bind:value={current} autocomplete="current-password" required /></label>
      <label>New password <input type="password" bind:value={next} autocomplete="new-password" required minlength="12" /></label>
      <button type="submit">Change</button>
    </form>

    <h2>API tokens</h2>
    <p class="note">For scripts: send <code>Authorization: Bearer &lt;token&gt;</code>. Tokens can't manage accounts.</p>
    <table>
      <tbody>
        {#each tokens as t (t.id)}
          <tr>
            <td>{t.name} <span class="note">…{t.hint} · {t.scopes.join(", ")} · used {when(t.last_used)}</span></td>
            <td><button class="quiet" onclick={() => deleteToken(t.id)}>delete</button></td>
          </tr>
        {/each}
      </tbody>
    </table>
    <form onsubmit={createToken}>
      <label>Name <input bind:value={tokenName} required placeholder="e.g. backup script" /></label>
      <p class="note">
        {#each SCOPES.filter((s) => s !== "admin" || account?.role === "admin") as scope (scope)}
          <label style="display:inline-flex;gap:0.3rem;margin-right:0.8rem">
            <input type="checkbox" value={scope} bind:group={tokenScopes} /> {scope}
          </label>
        {/each}
      </p>
      <button type="submit">Create token</button>
    </form>
    {#if newToken}
      <p class="warn">Copy the token now; it won't be shown again.</p>
      <pre>{newToken}</pre>
    {/if}

    {#if account?.role === "admin"}
      <h2>Users</h2>
      <table>
        <tbody>
          {#each users as u (u.id)}
            <tr>
              <td>{u.username} <span class="note">{u.role}{u.totp_enabled ? " · 2FA" : ""}</span></td>
              <td>{#if u.username !== account?.username}<button class="quiet" onclick={() => deleteUser(u)}>delete</button>{/if}</td>
            </tr>
          {/each}
        </tbody>
      </table>
      <form onsubmit={addUser}>
        <label>User name <input bind:value={newUser.username} required /></label>
        <label>Password <input type="password" bind:value={newUser.password} required minlength="12" autocomplete="new-password" /></label>
        <label>Role
          <select bind:value={newUser.role}><option value="user">user (search, ask)</option><option value="admin">admin (also setup)</option></select>
        </label>
        <button type="submit">Add user</button>
      </form>
      <p><a href="/setup/">Connect services →</a></p>
    {/if}
  {/if}

  <h2>Sign out</h2>
  <p class="note">Signing out also removes the offline copy from this device.</p>
  <button onclick={() => signOut()}>Sign out</button>
  {/if}
</main>
