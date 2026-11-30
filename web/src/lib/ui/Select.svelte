<script lang="ts">
import type { Snippet } from "svelte";
import type { HTMLSelectAttributes } from "svelte/elements";
import { fieldIds } from "./field.ts";
import Icon from "./Icon.svelte";

let {
  value = $bindable(),
  id,
  children,
  ...rest
}: HTMLSelectAttributes & { children: Snippet } = $props();
const field = fieldIds();
</script>

<div class="select">
  <select
    {...rest}
    id={id ?? field?.id}
    aria-describedby={field?.describedBy}
    aria-invalid={field?.invalid || undefined}
    bind:value
  >
    {@render children()}
  </select>
  <span class="chevron"><Icon name="chevron" size={16} /></span>
</div>

<style>
  .select {
    position: relative;
  }
  select {
    appearance: none;
    width: 100%;
    min-height: 40px;
    padding: 0 36px 0 var(--sp-3);
    border: 1px solid var(--line);
    border-radius: var(--r-sm);
    background: var(--surface);
    color: var(--fg);
    font-size: var(--t-base);
    text-overflow: ellipsis;
    cursor: pointer;
  }
  select:focus-visible {
    outline-offset: 0;
    border-color: var(--accent);
  }
  .chevron {
    position: absolute;
    right: 10px;
    top: 50%;
    transform: translateY(-50%);
    color: var(--muted);
    pointer-events: none;
  }
</style>
