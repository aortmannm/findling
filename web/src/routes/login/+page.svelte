<script lang="ts">
import { onMount } from "svelte";
import { postJson, problem } from "#lib/http.ts";

let username = $state("");
let password = $state("");
let code = $state("");
let needCode = $state(false);
let error = $state("");
let busy = $state(false);
let needsHttps = $state(false);

onMount(async () => {
  const state = (await (await fetch("/api/v1/auth/state")).json()) as {
    mode: "accounts" | "open" | null;
    needs_https: boolean;
  };
  if (state.mode === null) location.assign("/welcome/");
  if (state.mode === "open") location.assign("/");
  needsHttps = state.needs_https;
});

function next(): string {
  const target = new URLSearchParams(location.search).get("next") ?? "/";
  return target.startsWith("/") && !target.startsWith("//") ? target : "/";
}

async function submit(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  busy = true;
  error = "";
  const response = await postJson("/api/v1/auth/login", { username, password, code });
  busy = false;
  if (response.ok) {
    location.assign(next());
    return;
  }
  const detail = await problem(response);
  if (detail === "totp_required") {
    needCode = true;
    return;
  }
  if (response.status === 429) {
    const wait = response.headers.get("Retry-After");
    error = `Too many failed attempts. Try again in ${wait ?? "a few"} seconds.`;
    return;
  }
  error = detail;
}
</script>

<main class="page">
  <h1>Sign in to Recallo</h1>
  {#if needsHttps}
    <p class="warn">
      This connection is not encrypted, so Recallo refuses to sign in here. Open it through
      HTTPS, or, on a network you trust, set <code>RECALLO_AUTH__ALLOW_INSECURE_HTTP=true</code>.
    </p>
  {/if}
  <form onsubmit={submit}>
    <label>User name <input bind:value={username} autocomplete="username" required /></label>
    <label>
      Password
      <input type="password" bind:value={password} autocomplete="current-password" required />
    </label>
    {#if needCode}
      <label>
        Code from your authenticator app (or a recovery code)
        <input bind:value={code} autocomplete="one-time-code" inputmode="numeric" required />
      </label>
    {/if}
    {#if error}<p class="bad">{error}</p>{/if}
    <button type="submit" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
  </form>
</main>
