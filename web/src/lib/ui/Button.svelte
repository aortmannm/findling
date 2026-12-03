<script lang="ts">
import type { Snippet } from "svelte";
import type { HTMLButtonAttributes } from "svelte/elements";
import Spinner from "./Spinner.svelte";

type Props = HTMLButtonAttributes & {
  variant?: "primary" | "secondary" | "quiet" | "danger";
  size?: "sm" | "md";
  /** Shows a spinner next to the unchanged label; the button keeps its width. */
  busy?: boolean;
  full?: boolean;
  children: Snippet;
};

let {
  variant = "primary",
  size = "md",
  busy = false,
  full = false,
  type = "button",
  disabled,
  children,
  ...rest
}: Props = $props();
</script>

<button
  {...rest}
  {type}
  class="btn {variant} {size}"
  class:full
  class:busy
  disabled={disabled || busy}
  aria-busy={busy || undefined}
>
  <span class="spin" aria-hidden="true"><Spinner /></span>
  <span class="label">{@render children()}</span>
</button>

<style>
  .btn {
    position: relative;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--sp-2);
    border: 1px solid transparent;
    border-radius: var(--r-sm);
    font-weight: 600;
    line-height: 1.2;
    cursor: pointer;
    white-space: nowrap;
    transition:
      background var(--ease),
      border-color var(--ease),
      color var(--ease);
  }
  .md {
    min-height: 38px;
    padding: 0 var(--sp-4);
    font-size: var(--t-md);
  }
  .sm {
    min-height: 30px;
    padding: 0 var(--sp-3);
    font-size: var(--t-sm);
  }
  .full {
    width: 100%;
  }
  .label {
    display: inline-flex;
    align-items: center;
    gap: 6px;
  }
  /* Busy: the spinner moves into the left padding and the label shifts by the same
     amount with a transform, so the button's width never changes. */
  .spin {
    position: absolute;
    left: 9px;
    top: 50%;
    display: none;
    transform: translateY(-50%);
  }
  .sm .spin {
    left: 6px;
  }
  .busy .spin {
    display: inline-flex;
  }
  .busy .label {
    transform: translateX(8px);
    opacity: 0.85;
  }
  .sm.busy .label {
    transform: translateX(7px);
  }
  .primary {
    background: var(--accent);
    color: var(--on-accent);
  }
  .primary:hover:not(:disabled) {
    background: var(--accent-hover);
  }
  .secondary {
    background: var(--surface);
    border-color: var(--line);
    color: var(--fg);
  }
  .secondary:hover:not(:disabled) {
    background: var(--surface-2);
  }
  .quiet {
    background: transparent;
    color: var(--muted);
  }
  .quiet.sm,
  .quiet.md {
    padding: 0 var(--sp-2);
  }
  .quiet:hover:not(:disabled) {
    background: var(--accent-soft);
    color: var(--accent);
  }
  .danger {
    background: transparent;
    border-color: var(--line);
    color: var(--bad);
  }
  .danger:hover:not(:disabled) {
    background: var(--bad-soft);
  }
  .btn:disabled {
    cursor: not-allowed;
  }
  .btn:disabled:not(.busy) {
    opacity: 0.5;
  }
</style>
