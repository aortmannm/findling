<script lang="ts">
import type { Snippet } from "svelte";
import type { HTMLInputAttributes } from "svelte/elements";

type Props = Omit<HTMLInputAttributes, "type"> & {
  checked?: boolean;
  group?: string[];
  children: Snippet;
};
let { checked = $bindable(), group = $bindable(), value, children, ...rest }: Props = $props();
</script>

<label class="checkbox">
  {#if group !== undefined}
    <input {...rest} type="checkbox" {value} bind:group />
  {:else}
    <input {...rest} type="checkbox" {value} bind:checked />
  {/if}
  <span>{@render children()}</span>
</label>

<style>
  .checkbox {
    display: inline-flex;
    align-items: center;
    gap: var(--sp-2);
    font-size: var(--t-md);
    cursor: pointer;
  }
  input {
    width: 16px;
    height: 16px;
    margin: 0;
    accent-color: var(--accent);
    cursor: pointer;
  }
</style>
