<script lang="ts">
import { fieldIds } from "./field.ts";

let {
  checked = $bindable(false),
  id,
  label,
  disabled = false,
  onchange,
}: {
  checked?: boolean;
  id?: string;
  /** Accessible name when the switch is not inside a Field or next to visible text. */
  label?: string;
  disabled?: boolean;
  onchange?: (checked: boolean) => void;
} = $props();
const field = fieldIds();

function toggle(): void {
  checked = !checked;
  onchange?.(checked);
}
</script>

<button
  type="button"
  role="switch"
  class="switch"
  id={id ?? field?.id}
  aria-checked={checked}
  aria-label={label}
  aria-describedby={field?.describedBy}
  {disabled}
  onclick={toggle}
>
  <span class="thumb"></span>
</button>

<style>
  .switch {
    position: relative;
    flex: none;
    width: 38px;
    height: 22px;
    padding: 0;
    border: none;
    border-radius: var(--r-pill);
    background: color-mix(in srgb, var(--muted) 45%, var(--line));
    cursor: pointer;
    transition: background var(--ease);
  }
  .switch[aria-checked="true"] {
    background: var(--accent);
  }
  .thumb {
    position: absolute;
    top: 3px;
    left: 3px;
    width: 16px;
    height: 16px;
    border-radius: 50%;
    background: #fff;
    box-shadow: 0 1px 2px rgb(0 0 0 / 0.25);
    transition: transform var(--ease);
  }
  .switch[aria-checked="true"] .thumb {
    transform: translateX(16px);
  }
  .switch:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
</style>
