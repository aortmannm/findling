<script lang="ts">
import type { Snippet } from "svelte";
import { provideField, uid } from "./field.ts";

let {
  label,
  hint,
  error,
  required = false,
  children,
}: { label: string; hint?: string; error?: string; required?: boolean; children: Snippet } =
  $props();

const id = uid("field");
const hintId = `${id}-hint`;
const errorId = `${id}-error`;

provideField({
  id,
  get describedBy() {
    return [hint ? hintId : "", error ? errorId : ""].filter(Boolean).join(" ") || undefined;
  },
  get invalid() {
    return Boolean(error);
  },
});
</script>

<div class="field">
  <label for={id}>{label}{#if required}<span class="req" aria-hidden="true"> *</span>{/if}</label>
  {@render children()}
  {#if hint}<p class="hint" id={hintId}>{hint}</p>{/if}
  {#if error}<p class="error" id={errorId}>{error}</p>{/if}
</div>

<style>
  .field {
    display: grid;
    gap: 6px;
  }
  label {
    font-size: var(--t-md);
    font-weight: 500;
  }
  .req {
    color: var(--muted);
  }
  .hint,
  .error {
    font-size: var(--t-sm);
    color: var(--muted);
  }
  .error {
    color: var(--bad);
  }
</style>
