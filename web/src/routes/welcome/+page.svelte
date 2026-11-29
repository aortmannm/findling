<script lang="ts">
import QRCode from "qrcode";
import { onMount } from "svelte";
import { postJson, problem } from "#lib/http.ts";

type Mode = "open" | "password" | "password-2fa";
type Step = "code" | "mode" | "account" | "totp" | "recovery";

let step = $state<Step>("mode");
let code = $state("");
let mode = $state<Mode>("password-2fa");
let username = $state("");
let password = $state("");
let repeat = $state("");
let totpSecret = $state("");
let totpQr = $state("");
let totpCode = $state("");
let recovery = $state<string[]>([]);
let error = $state("");
let busy = $state(false);

onMount(async () => {
  const state = (await (await fetch("/api/v1/auth/state")).json()) as {
    mode: string | null;
    setup_code_required: boolean;
  };
  if (state.mode !== null) location.assign("/");
  if (state.setup_code_required) step = "code";
});

async function configure(body: Record<string, string>): Promise<boolean> {
  busy = true;
  error = "";
  const response = await postJson("/api/v1/auth/configure", { code, ...body });
  busy = false;
  if (!response.ok) error = await problem(response);
  return response.ok;
}

async function chooseMode(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (mode !== "open") {
    step = "account";
    return;
  }
  if (await configure({ mode: "open" })) location.assign("/");
  else if (error.includes("setup code")) step = "code";
}

async function createAdmin(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (password !== repeat) {
    error = "The passwords differ.";
    return;
  }
  if (!(await configure({ mode: "accounts", username, password }))) {
    if (error.includes("setup code")) step = "code";
    return;
  }
  if (mode === "password") {
    location.assign("/");
    return;
  }
  const response = await postJson("/api/v1/auth/totp/start", {});
  const body = (await response.json()) as { secret: string; uri: string };
  totpSecret = body.secret;
  totpQr = await QRCode.toDataURL(body.uri, { margin: 1, width: 220 });
  step = "totp";
}

async function enableTotp(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  const response = await postJson("/api/v1/auth/totp/enable", { code: totpCode });
  if (!response.ok) {
    error = await problem(response);
    return;
  }
  recovery = ((await response.json()) as { recovery_codes: string[] }).recovery_codes;
  error = "";
  step = "recovery";
}
</script>

<main class="page">
  <h1>Welcome to Recallo</h1>

  {#if step === "code"}
    <p>
      To set Recallo up, enter the one-time setup code from the server log, e.g.
      <code>docker compose logs recallo</code>.
    </p>
    <form onsubmit={(e) => { e.preventDefault(); step = "mode"; error = ""; }}>
      <label>Setup code <input bind:value={code} autocomplete="off" required /></label>
      {#if error}<p class="bad">{error}</p>{/if}
      <button type="submit">Next</button>
    </form>
  {:else if step === "mode"}
    <p>How should Recallo be protected?</p>
    <form onsubmit={chooseMode}>
      <label class="choice">
        <input type="radio" bind:group={mode} value="password-2fa" />
        <span><strong>Password and two-factor codes</strong> (recommended if Recallo is reachable
          from the internet)</span>
      </label>
      <label class="choice">
        <input type="radio" bind:group={mode} value="password" />
        <span><strong>Password</strong></span>
      </label>
      <label class="choice">
        <input type="radio" bind:group={mode} value="open" />
        <span><strong>No login</strong>, for use in a private network or VPN</span>
      </label>
      {#if mode === "open"}
        <p class="warn">Anyone who can reach this address can see everything Recallo indexes.</p>
      {/if}
      {#if error}<p class="bad">{error}</p>{/if}
      <button type="submit" disabled={busy}>{mode === "open" ? "Finish" : "Next"}</button>
    </form>
  {:else if step === "account"}
    <p>Create the admin account.</p>
    <form onsubmit={createAdmin}>
      <label>User name <input bind:value={username} autocomplete="username" required /></label>
      <label>
        Password (at least 12 characters; a few random words work well)
        <input type="password" bind:value={password} autocomplete="new-password" required minlength="12" />
      </label>
      <label>
        Repeat the password
        <input type="password" bind:value={repeat} autocomplete="new-password" required />
      </label>
      {#if error}<p class="bad">{error}</p>{/if}
      <button type="submit" disabled={busy}>Create admin</button>
    </form>
  {:else if step === "totp"}
    <p>
      Scan this with your authenticator app (Authy, Google Authenticator, Aegis, 2FAS, ...),
      then enter the code it shows.
    </p>
    <img src={totpQr} alt="QR code for the authenticator app" width="220" height="220" />
    <p class="note">Or enter the key by hand: <code>{totpSecret}</code></p>
    <form onsubmit={enableTotp}>
      <label>Code <input bind:value={totpCode} inputmode="numeric" autocomplete="one-time-code" required /></label>
      {#if error}<p class="bad">{error}</p>{/if}
      <button type="submit">Turn on</button>
    </form>
    <p><a href="/">Skip for now</a></p>
  {:else}
    <p class="good">Two-factor codes are on.</p>
    <p class="warn">
      Recovery codes: each works once if you lose your phone. Store them somewhere safe now;
      they won't be shown again.
    </p>
    <pre>{recovery.join("\n")}</pre>
    <p><a href="/setup/">Next: connect your services →</a></p>
  {/if}
</main>

<style>
  .choice {
    display: flex !important;
    gap: 0.6rem;
    align-items: flex-start;
    padding: 0.6rem;
    border: 1px solid color-mix(in srgb, CanvasText 20%, transparent);
    border-radius: 0.5rem;
  }
</style>
