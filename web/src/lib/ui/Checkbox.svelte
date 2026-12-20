<script lang="ts">
import type { Snippet } from "svelte";
import type { HTMLInputAttributes } from "svelte/elements";

type Props = Omit<HTMLInputAttributes, "type"> & {
  checked?: boolean;
  group?: string[];
  children: Snippet;
};
let { checked = $bindable(), group = $bindable(), value, children, ...rest }: Props = $props();

// `bind:group` links only the inputs of one component instance, so each
// Checkbox would replace the selection with its own value. Add/remove by hand.
function toggle(event: Event & { currentTarget: HTMLInputElement }): void {
  const v = String(value);
  const others = (group ?? []).filter((g: string) => g !== v);
  group = event.currentTarget.checked ? [...others, v] : others;
}
</script>

<label class="checkbox">
  {#if group !== undefined}
    <input {...rest} type="checkbox" {value} checked={group.includes(String(value))} onchange={toggle} />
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
