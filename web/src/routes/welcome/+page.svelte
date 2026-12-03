<script lang="ts">
import QRCode from "qrcode";
import { onMount } from "svelte";
import { apiProblem, postJson, problem } from "#lib/http.ts";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import Field from "#lib/ui/Field.svelte";
import Icon from "#lib/ui/Icon.svelte";
import Input from "#lib/ui/Input.svelte";
import Logo from "#lib/ui/Logo.svelte";
import Notice from "#lib/ui/Notice.svelte";
import RadioCard from "#lib/ui/RadioCard.svelte";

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
let errorCode = "";
let busy = $state(false);

onMount(async () => {
  const state = (await (await fetch("/api/v1/auth/state")).json()) as {
    mode: string | null;
    setup_code_required: boolean;
  };
  if (state.mode !== null) location.assign("/");
  if (state.setup_code_required) {
    needCode = true;
    step = "code";
  }
});

async function configure(body: Record<string, string>): Promise<boolean> {
  busy = true;
  error = "";
  const response = await postJson("/api/v1/auth/configure", { code, ...body });
  busy = false;
  errorCode = "";
  if (!response.ok) ({ message: error, code: errorCode } = await apiProblem(response));
  return response.ok;
}

async function chooseMode(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (mode !== "open") {
    step = "account";
    return;
  }
  if (await configure({ mode: "open" })) location.assign("/");
  else if (errorCode === "setup_code_required") step = "code";
}

async function createAdmin(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (password !== repeat) {
    error = "The passwords differ.";
    return;
  }
  if (!(await configure({ mode: "accounts", username, password }))) {
    if (errorCode === "setup_code_required") step = "code";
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

let needCode = $state(false);
let copied = $state(false);

/** The steps this setup walks through; "code" only when the server asks for one. */
const steps = $derived.by((): Step[] => {
  const all: Step[] = needCode ? ["code", "mode"] : ["mode"];
  if (mode !== "open") all.push("account");
  if (mode === "password-2fa") all.push("totp", "recovery");
  return all;
});

async function copyCodes(): Promise<void> {
  await navigator.clipboard.writeText(recovery.join("\n"));
  copied = true;
}
</script>

<svelte:head><title>Welcome · Findling</title></svelte:head>

<div class="wizard">
  <div class="brand"><Logo size={32} /></div>
  <div class="card">
    <p class="step num">Step {Math.max(1, steps.indexOf(step) + 1)} of {steps.length}</p>

    {#if step === "code"}
      <h1>Welcome to Findling</h1>
      <p class="muted">
        To set Findling up, enter the one-time setup code from the server log, e.g.
        <code>docker compose logs findling</code>.
      </p>
      <form onsubmit={(e) => { e.preventDefault(); step = "mode"; error = ""; }}>
        <Field label="Setup code"><Input bind:value={code} autocomplete="off" required /></Field>
        {#if error}<Notice tone="bad">{error}</Notice>{/if}
        <Button type="submit" full>Next</Button>
      </form>
    {:else if step === "mode"}
      <h1>How should Findling be protected?</h1>
      <form onsubmit={chooseMode}>
        <div class="choices" role="radiogroup" aria-label="Protection">
          <RadioCard bind:group={mode} name="mode" value="password-2fa" title="Password and two-factor codes">
            Recommended if Findling is reachable from the internet.
          </RadioCard>
          <RadioCard bind:group={mode} name="mode" value="password" title="Password" />
          <RadioCard bind:group={mode} name="mode" value="open" title="No login">
            For use in a private network or VPN.
          </RadioCard>
        </div>
        {#if mode === "open"}
          <Notice tone="warn">Anyone who can reach this address can see everything Findling indexes.</Notice>
        {/if}
        {#if error}<Notice tone="bad">{error}</Notice>{/if}
        <Button type="submit" busy={busy} full>{mode === "open" ? "Finish" : "Next"}</Button>
      </form>
    {:else if step === "account"}
      <h1>Create the admin account</h1>
      <form onsubmit={createAdmin}>
        <Field label="User name"><Input bind:value={username} autocomplete="username" required /></Field>
        <Field label="Password" hint="At least 12 characters; a few random words work well.">
          <Input type="password" bind:value={password} autocomplete="new-password" required minlength={12} />
        </Field>
        <Field label="Repeat the password">
          <Input type="password" bind:value={repeat} autocomplete="new-password" required />
        </Field>
        {#if error}<Notice tone="bad">{error}</Notice>{/if}
        <Button type="submit" busy={busy} full>Create admin</Button>
      </form>
    {:else if step === "totp"}
      <h1>Turn on two-factor codes</h1>
      <p class="muted">
        Scan this with your authenticator app (Authy, Google Authenticator, Aegis, 2FAS, ...), then
        enter the code it shows.
      </p>
      <Card>
        <div class="qr">
          <img src={totpQr} alt="QR code for the authenticator app" width="200" height="200" />
          <p class="muted small">Or enter the key by hand: <code>{totpSecret}</code></p>
        </div>
      </Card>
      <form onsubmit={enableTotp}>
        <Field label="Code">
          <Input bind:value={totpCode} inputmode="numeric" autocomplete="one-time-code" required />
        </Field>
        {#if error}<Notice tone="bad">{error}</Notice>{/if}
        <Button type="submit" full>Turn on</Button>
      </form>
      <p class="center"><a href="/">Skip for now</a></p>
    {:else}
      <h1>Two-factor codes are on</h1>
      <Notice tone="warn" title="Save your recovery codes">
        Each works once if you lose your phone. Store them somewhere safe now; they won't be shown
        again.
      </Notice>
      <div class="codes">
        <pre>{recovery.join("\n")}</pre>
        <Button size="sm" variant="secondary" onclick={copyCodes}>
          <Icon name={copied ? "check" : "copy"} size={14} /> {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <a class="next" href="/setup/">Next: connect your services →</a>
    {/if}
  </div>
</div>

<style>
  .wizard {
    width: 100%;
    max-width: 28rem;
    display: grid;
    gap: var(--sp-5);
  }
  .brand {
    display: flex;
    justify-content: center;
  }
  .card {
    display: grid;
    gap: var(--sp-4);
    padding: var(--sp-6);
    background: var(--surface);
    border: 1px solid var(--line);
    border-radius: var(--r);
  }
  .step {
    color: var(--accent);
    font-size: var(--t-xs);
    font-weight: 700;
    letter-spacing: 0.07em;
    text-transform: uppercase;
  }
  h1 {
    font-size: var(--t-xl);
  }
  form,
  .choices {
    display: grid;
    gap: var(--sp-3);
  }
  form {
    gap: var(--sp-4);
  }
  .qr {
    display: grid;
    justify-items: center;
    gap: var(--sp-3);
    text-align: center;
  }
  .qr img {
    border-radius: var(--r-sm);
    background: #fff;
  }
  .qr code {
    overflow-wrap: anywhere;
  }
  .small {
    font-size: var(--t-sm);
  }
  .center {
    text-align: center;
    font-size: var(--t-md);
  }
  .codes {
    display: grid;
    gap: var(--sp-2);
    justify-items: start;
  }
  pre {
    width: 100%;
    margin: 0;
    padding: var(--sp-3) var(--sp-4);
    background: var(--surface-2);
    border-radius: var(--r-sm);
    font-size: var(--t-md);
    line-height: 1.7;
    columns: 2;
  }
  .next {
    font-weight: 600;
  }
</style>
