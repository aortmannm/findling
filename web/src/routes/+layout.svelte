<script lang="ts">
import "#lib/styles/base.css";
import type { Snippet } from "svelte";
import { page } from "$app/state";
import { app } from "#lib/app.svelte.ts";
import { offlineCopy } from "#lib/offlineCopy.svelte.ts";
import AppShell from "#lib/ui/AppShell.svelte";

let { children }: { children: Snippet } = $props();

/** Sign-in and first-run pages stand alone, without navigation. */
const bare = $derived(["/login/", "/welcome/"].includes(page.url.pathname));

$effect(() => {
  if (bare) return;
  app.start();
  offlineCopy.start();
});
</script>

{#if bare}
  <main class="bare">{@render children()}</main>
{:else}
  <AppShell>{@render children()}</AppShell>
{/if}

<style>
  .bare {
    display: grid;
    place-items: start center;
    min-height: 100dvh;
    padding: max(8vh, var(--sp-8)) var(--sp-4) var(--sp-8);
  }
</style>
