<script lang="ts" module>
export interface AccessState {
  mode: "accounts" | "open" | null;
  mode_fixed: boolean;
}
</script>

<script lang="ts">
import { tick } from "svelte";
import { app } from "#lib/app.svelte.ts";
import { apiFetch, me } from "#lib/http.ts";
import Badge from "#lib/ui/Badge.svelte";
import Button from "#lib/ui/Button.svelte";
import Card from "#lib/ui/Card.svelte";
import FieldBox from "#lib/ui/Field.svelte";
import Icon from "#lib/ui/Icon.svelte";
import Input from "#lib/ui/Input.svelte";
import Notice from "#lib/ui/Notice.svelte";

let { access = $bindable() }: { access: AccessState } = $props();

const SETUP_CODE_HINT =
  "Run “findling auth setup-code” on the server (or “docker exec findling findling auth setup-code”).";

const empty = { code: "", current_password: "", totp_code: "", username: "", password: "" };
let form = $state({ ...empty });
let open = $state(false);
let useCode = $state(false);
let busy = $state(false);
let error = $state("");
let announcement = $state("");
let trigger = $state<HTMLElement>();
let panel = $state<HTMLElement>();

const isProtected = $derived(access.mode === "accounts");
/** Unknown (no account loaded) shows the code as optional rather than hiding it. */
const totpKnown = $derived(app.account !== null && app.account.via === "session");
const totpOn = $derived(app.account?.totp_enabled ?? false);
const target = $derived(isProtected ? "open" : "accounts");

function reset(): void {
  form = { ...empty };
  useCode = false;
  error = "";
}

async function expand(): Promise<void> {
  reset();
  announcement = "";
  open = true;
  await tick();
  panel?.querySelector("input")?.focus();
}

async function collapse(): Promise<void> {
  open = false;
  reset();
  await tick();
  trigger?.querySelector("button")?.focus();
}

async function swapToCode(value: boolean): Promise<void> {
  useCode = value;
  form = { ...empty };
  error = "";
  await tick();
  panel?.querySelector("input")?.focus();
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === "Escape" && !busy) {
    event.preventDefault();
    void collapse();
  }
}

async function submit(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  busy = true;
  error = "";
  try {
    const response = await apiFetch("/api/v1/auth/configure", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: target, ...form }),
    });
    if (!response.ok) {
      error = ((await response.json()) as { detail: string }).detail;
      // The disabled submit button dropped focus; put it back where the retry starts.
      await tick();
      panel?.querySelector("input")?.focus();
      return;
    }
    if (target === "accounts") {
      // A session for the (new) admin was started: set up two-factor next.
      location.assign("/account/");
      return;
    }
    access = (await response.json()) as AccessState;
    app.account = await me();
    open = false;
    reset();
    announcement = "Sign-in is off. Anyone who can reach this address sees everything Findling indexes.";
  } finally {
    busy = false;
  }
}
</script>

<Card title="Access">
  <div class="status">
    <span class="tile" class:warn={!isProtected} aria-hidden="true">
      <Icon name={isProtected ? "lock" : "unlock"} size={20} />
    </span>
    <div class="text">
      <p class="title">
        {isProtected ? "Sign-in required" : "No sign-in"}
        <Badge tone={isProtected ? "good" : "warn"}>{isProtected ? "Protected" : "Open"}</Badge>
      </p>
      <p class="sub">
        {#if isProtected}
          Accounts with password{totpOn ? " and two-factor" : ""}
        {:else}
          Anyone who can reach this address sees everything Findling indexes
        {/if}
      </p>
    </div>
    {#if !access.mode_fixed}
      <div class="action" class:hidden={open} bind:this={trigger}>
        <Button
          variant={isProtected ? "danger" : "primary"}
          aria-expanded={open}
          aria-controls="access-confirm"
          onclick={expand}
        >
          {isProtected ? "Turn off sign-in" : "Require sign-in"}
        </Button>
      </div>
    {/if}
  </div>

  {#if access.mode_fixed}
    <p class="muted small">Fixed in the configuration (<code>auth.mode</code>); change it there.</p>
  {/if}

  <p class="visually-hidden" aria-live="polite">{announcement}</p>

  {#if !access.mode_fixed}
    <div class="expander" class:open id="access-confirm" inert={!open}>
      <div class="inner" bind:this={panel}>
        {#if open}
          <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
          <form class="confirm" onsubmit={submit} onkeydown={onKeydown}>
            {#if isProtected}
              <Notice tone="warn" title="Everything becomes visible without signing in">
                Anyone who can reach this address will see everything Findling indexes. This only works
                from a private network.
              </Notice>
            {:else}
              <Notice tone="info" title="Everyone will need to sign in">
                After the switch you are signed in as admin and can set up two-factor.
              </Notice>
            {/if}

            <fieldset>
              <legend>{isProtected ? "Confirm it's you" : "Confirm with a setup code"}</legend>
              {#if isProtected && !useCode}
                <FieldBox label="Password">
                  <Input type="password" bind:value={form.current_password} autocomplete="current-password" required />
                </FieldBox>
                {#if totpOn || !totpKnown}
                  <FieldBox label={totpOn ? "Two-factor code" : "Two-factor code (if on)"}>
                    <Input
                      bind:value={form.totp_code}
                      autocomplete="one-time-code"
                      inputmode="numeric"
                      required={totpOn}
                    />
                  </FieldBox>
                {/if}
                <div>
                  <button type="button" class="link" onclick={() => swapToCode(true)}>
                    Locked out? Use a setup code instead
                  </button>
                </div>
              {:else}
                <FieldBox label="Setup code" hint={SETUP_CODE_HINT}>
                  <Input bind:value={form.code} autocomplete="off" spellcheck="false" required />
                </FieldBox>
                {#if isProtected}
                  <div>
                    <button type="button" class="link" onclick={() => swapToCode(false)}>
                      Use your password instead
                    </button>
                  </div>
                {/if}
              {/if}
            </fieldset>

            {#if !isProtected}
              <fieldset>
                <legend>Admin account</legend>
                <p class="muted small">Only if no account exists yet.</p>
                <FieldBox label="User name">
                  <Input bind:value={form.username} autocomplete="username" />
                </FieldBox>
                <FieldBox label="Password">
                  <Input type="password" bind:value={form.password} autocomplete="new-password" />
                </FieldBox>
              </fieldset>
            {/if}

            {#if error}<Notice tone="bad">{error}</Notice>{/if}

            <div class="buttons">
              <Button variant="quiet" onclick={collapse} disabled={busy}>Cancel</Button>
              <Button type="submit" variant={isProtected ? "danger" : "primary"} {busy}>
                {isProtected ? "Turn off sign-in" : "Require sign-in"}
              </Button>
            </div>
          </form>
        {/if}
      </div>
    </div>
  {/if}
</Card>

<style>
  .status {
    display: flex;
    align-items: center;
    gap: var(--sp-3);
    flex-wrap: wrap;
  }
  .tile {
    display: grid;
    place-items: center;
    flex: none;
    width: 40px;
    height: 40px;
    border-radius: var(--r-sm);
    background: var(--accent-soft);
    color: var(--accent);
  }
  .tile.warn {
    background: var(--warn-soft);
    color: var(--warn);
  }
  .text {
    flex: 1 1 14rem;
    min-width: 0;
  }
  .title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--sp-2);
    font-weight: 600;
  }
  .sub {
    margin-top: 2px;
    font-size: var(--t-sm);
    color: var(--muted);
  }
  .action {
    margin-left: auto;
  }
  .action.hidden {
    display: none;
  }
  /* Reserved-height expand: the row grows from 0fr to 1fr, so nothing jumps. */
  .expander {
    display: grid;
    grid-template-rows: 0fr;
    margin-top: calc(-1 * var(--sp-4));
    transition:
      grid-template-rows 220ms ease,
      margin-top 220ms ease;
  }
  .expander.open {
    grid-template-rows: 1fr;
    margin-top: 0;
  }
  .inner {
    min-height: 0;
    overflow: hidden;
  }
  .confirm {
    display: grid;
    gap: var(--sp-4);
    padding-top: var(--sp-4);
    border-top: 1px solid var(--line);
  }
  fieldset {
    display: grid;
    gap: var(--sp-3);
    margin: 0;
    padding: 0;
    border: 0;
    min-width: 0;
  }
  legend {
    padding: 0;
    margin-bottom: var(--sp-3);
    font-size: var(--t-sm);
    font-weight: 600;
    color: var(--muted);
  }
  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--accent);
    font-size: var(--t-sm);
    cursor: pointer;
  }
  .link:hover {
    text-decoration: underline;
  }
  .buttons {
    display: flex;
    justify-content: flex-end;
    flex-wrap: wrap;
    gap: var(--sp-2);
  }
  .small {
    font-size: var(--t-sm);
  }
  @media (prefers-reduced-motion: reduce) {
    .expander {
      transition: none;
    }
  }
</style>
