<script lang="ts">
import type { HTMLTextareaAttributes } from "svelte/elements";
import { fieldIds } from "./field.ts";

let { value = $bindable(), id, ...rest }: HTMLTextareaAttributes = $props();
const field = fieldIds();
</script>

<textarea
  {...rest}
  class="textarea"
  id={id ?? field?.id}
  aria-describedby={field?.describedBy}
  aria-invalid={field?.invalid || undefined}
  bind:value
></textarea>

<style>
  .textarea {
    width: 100%;
    min-height: 88px;
    padding: var(--sp-2) var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--fg);
    font-size: var(--t-base);
    resize: vertical;
  }
  .textarea:focus-visible {
    outline-offset: 0;
    border-color: var(--accent);
  }
</style>
