<script lang="ts">
import type { HTMLButtonAttributes } from "svelte/elements";
import Icon, { type IconName } from "./Icon.svelte";

type Props = HTMLButtonAttributes & { icon: IconName; label: string };
let { icon, label, type = "button", ...rest }: Props = $props();
</script>

<button {...rest} {type} class="icon-btn" aria-label={label} title={label}>
  <Icon name={icon} />
</button>

<style>
  .icon-btn {
    display: inline-grid;
    place-items: center;
    width: 34px;
    height: 34px;
    border: none;
    border-radius: var(--r-sm);
    background: transparent;
    color: var(--muted);
    cursor: pointer;
  }
  .icon-btn:hover:not(:disabled) {
    background: var(--surface-2);
    color: var(--fg);
  }
  .icon-btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
</style>
