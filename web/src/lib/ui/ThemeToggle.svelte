<script lang="ts">
import { THEMES, theme } from "../theme.svelte.ts";
import IconButton from "./IconButton.svelte";

/** One button that steps System → Light → Dark; the Account page has the full choice. */
const now = $derived(THEMES.find((t) => t.value === theme.choice) ?? THEMES[0]);
const then = $derived(THEMES.find((t) => t.value === theme.next()) ?? THEMES[0]);
</script>

{#if now && then}
  <IconButton
    icon={now.icon}
    label="Theme: {now.label}. Switch to {then.label}"
    onclick={() => theme.set(then.value)}
  />
{/if}
