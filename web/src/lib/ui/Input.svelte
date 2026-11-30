<script lang="ts">
import type { HTMLInputAttributes } from "svelte/elements";
import { fieldIds } from "./field.ts";

let { value = $bindable(), id, ...rest }: HTMLInputAttributes = $props();
const field = fieldIds();
</script>

<input
  {...rest}
  class="input"
  id={id ?? field?.id}
  aria-describedby={field?.describedBy}
  aria-invalid={field?.invalid || undefined}
  bind:value
/>

<style>
  .input {
    width: 100%;
    min-height: 40px;
    padding: 0 var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--fg);
    font-size: var(--t-base);
    transition: border-color var(--ease);
  }
  .input::placeholder {
    color: var(--muted);
    opacity: 0.8;
  }
  .input:hover {
    border-color: color-mix(in srgb, var(--muted) 45%, var(--line));
  }
  .input:focus-visible {
    outline-offset: 0;
    border-color: var(--accent);
  }
  .input[aria-invalid="true"] {
    border-color: var(--bad);
  }
  .input:disabled {
    opacity: 0.6;
  }
</style>
