<script lang="ts">
import { onMount } from "svelte";
import { apiProblem, postJson } from "#lib/http.ts";
import Button from "#lib/ui/Button.svelte";
import Field from "#lib/ui/Field.svelte";
import Input from "#lib/ui/Input.svelte";
import Logo from "#lib/ui/Logo.svelte";
import Notice from "#lib/ui/Notice.svelte";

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
  const failure = await apiProblem(response);
  if (failure.code === "totp_required") {
    needCode = true;
    return;
  }
  if (failure.code === "throttled") {
    const wait = response.headers.get("Retry-After");
    error = `Too many failed attempts. Try again in ${wait ?? "a few"} seconds.`;
    return;
  }
  error = failure.message;
}
</script>

<svelte:head><title>Sign in · Findling</title></svelte:head>

<div class="auth-card">
  <div class="brand"><Logo size={32} /></div>
  <h1>Sign in</h1>
  {#if needsHttps}
    <Notice tone="warn" title="Not encrypted">
      Findling refuses to sign in over this connection. Open it through HTTPS, or, on a network you
      trust, set <code>FINDLING_AUTH__ALLOW_INSECURE_HTTP=true</code>.
    </Notice>
  {/if}
  <form onsubmit={submit}>
    <Field label="User name"><Input bind:value={username} autocomplete="username" required /></Field>
    <Field label="Password">
      <Input type="password" bind:value={password} autocomplete="current-password" required />
    </Field>
    {#if needCode}
      <Field label="Code from your authenticator app" hint="Or one of your recovery codes.">
        <Input bind:value={code} autocomplete="one-time-code" inputmode="numeric" required />
      </Field>
    {/if}
    {#if error}<Notice tone="bad">{error}</Notice>{/if}
    <Button type="submit" busy={busy} full>Sign in</Button>
  </form>
</div>

<style>
  .auth-card {
    width: 100%;
    max-width: 24rem;
    display: grid;
    gap: var(--sp-5);
    padding: var(--sp-8) var(--sp-6);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r);
  }
  .brand {
    display: flex;
    justify-content: center;
  }
  h1 {
    font-size: var(--t-xl);
    text-align: center;
  }
  form {
    display: grid;
    gap: var(--sp-4);
  }
</style>
